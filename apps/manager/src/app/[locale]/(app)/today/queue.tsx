"use client";

import { Badge } from "@resana/ui/badge";
import { Button } from "@resana/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@resana/ui/card";
import { Field } from "@resana/ui/field";
import { NativeSelect } from "@resana/ui/select";
import { CalendarCheck, ChevronRight, PhoneCall } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useSearchParams } from "next/navigation";
import { useEffect, useRef } from "react";
import { AppLink } from "@/components/app-link";
import type { components } from "@/lib/api/schema";
import { formatter } from "@/lib/format";
import { filterQuery, shiftAt, slotFilters } from "./slot-filters";

type Slot = components["schemas"]["fori_api__schemas__work__SlotOut"];
const saved = "fori:today:position";
const optionSets = {
  shift: ["morning", "afternoon", "evening"],
  kind: ["group_interview", "trial_shift"],
  queue: ["call", "confirmed", "attended", "free"],
} as const;

// Only store an opaque slot key and an ordinal in this tab. No contact details.
function remember(slot: Slot, position: number, suffix: string) {
  try {
    sessionStorage.setItem(saved, JSON.stringify({ slot: slot.id, position, suffix, at: Date.now() }));
  } catch {
    /* private browsing */
  }
}

export function ShiftQueue({ slots }: { slots: Slot[] }) {
  const query = useSearchParams();
  const locale = useLocale();
  const f = formatter(locale);
  const t = useTranslations("today");
  const d = useTranslations("dashboard.kinds");
  const filters = slotFilters(query);
  const suffix = filterQuery(filters);
  const branches = Array.from(new Map(slots.map((s) => [s.branch_id, s.branch_name] as const)));
  const list = useRef<HTMLUListElement>(null);
  const controls = useRef<HTMLDivElement>(null);
  const filtered = slots.filter(
    (s) =>
      (!filters.branch || s.branch_id === filters.branch) &&
      (!filters.shift || shiftAt(s.starts_at) === filters.shift) &&
      (!filters.kind || s.kind === filters.kind) &&
      (!filters.queue || s[filters.queue] > 0),
  );
  const update = (name?: string, value?: string) => {
    const next = new URL(window.location.href);
    // replaceState is synchronous. The router snapshot may still be one tap behind.
    next.search = name ? filterQuery({ ...slotFilters(next.searchParams), [name]: value }) : "";
    next.hash = "";
    window.history.replaceState(null, "", next);
  };
  useEffect(() => {
    let frame = 0;
    try {
      const raw = sessionStorage.getItem(saved);
      if (!raw) return;
      const last = JSON.parse(raw);
      if (last.suffix !== suffix || Date.now() - last.at > 3600000) return;
      frame = requestAnimationFrame(() => {
        sessionStorage.removeItem(saved);
        const links = Array.from(list.current?.querySelectorAll<HTMLAnchorElement>("a[data-slot-key]") ?? []);
        const focus =
          links.find((link) => link.dataset.slotKey === last.slot) ??
          links[Math.min(last.position, links.length - 1)] ??
          controls.current;
        focus?.focus({ preventScroll: true });
        focus?.scrollIntoView({ block: "center", behavior: "instant" });
      });
    } catch {
      /* Private browsing still restores the URL filters. */
    }
    return () => cancelAnimationFrame(frame);
  }, [suffix]);
  const total = filtered.reduce((sum, s) => sum + s.call, 0);
  return (
    <div className="shift-queue grid min-w-0 gap-5">
      <div ref={controls} tabIndex={-1} className="grid min-w-0 grid-cols-2 gap-3 lg:grid-cols-4">
        <Field label={t("branch")}>
          <NativeSelect name="branch" value={filters.branch} onChange={(e) => update("branch", e.target.value)}>
            <option value="">{t("allBranches")}</option>
            {branches.map(([id, name]) => (
              <option value={id} key={id}>
                {name}
              </option>
            ))}
          </NativeSelect>
        </Field>
        {(["shift", "kind", "queue"] as const).map((key) => (
          <Field label={t(key)} key={key}>
            <NativeSelect name={key} value={filters[key]} onChange={(e) => update(key, e.target.value)}>
              <option value="">{t("all")}</option>
              {optionSets[key].map((value) => (
                <option key={value} value={value}>
                  {t(`filters.${value}`)}
                </option>
              ))}
            </NativeSelect>
          </Field>
        ))}
      </div>
      <div className="flex min-h-11 flex-wrap items-center gap-x-3 gap-y-1 border-b border-line pb-3">
        <p role="status" className="inline-flex items-center gap-2 text-sm">
          <CalendarCheck aria-hidden className="size-4 text-muted" />
          {t("showing", { count: filtered.length, total: slots.length })}
        </p>
        {total > 0 ? (
          <Badge tone="warning">
            <PhoneCall aria-hidden />
            {t("call", { count: total })}
          </Badge>
        ) : null}
        {suffix ? (
          <Button variant="ghost" className="ms-auto" onClick={() => update()}>
            {t("clear")}
          </Button>
        ) : null}
      </div>
      {filtered.length === 0 ? <p className="py-6 text-center text-sm text-muted">{t("noMatch")}</p> : null}
      <ul className="grid gap-4 md:grid-cols-2 xl:grid-cols-3" ref={list} aria-label={t("title")}>
        {filtered.map((slot, index) => (
          <li key={slot.id} className="min-w-0">
            <AppLink
              href={`/today/${slot.id}${suffix}`}
              data-slot-key={slot.id}
              onClick={(event) => {
                if (!event.metaKey && !event.ctrlKey && !event.shiftKey) remember(slot, index, suffix);
              }}
              className="block h-full scroll-mt-24 rounded-xl focus-visible:outline-2 focus-visible:outline-offset-2"
            >
              <Card interactive className="h-full">
                <CardHeader>
                  <CardTitle icon={false} className="flex flex-wrap items-center justify-between gap-2">
                    <time dateTime={slot.starts_at} dir="ltr">
                      {f.time(slot.starts_at)}
                    </time>
                    <Badge tone={slot.kind === "trial_shift" ? "product" : "info"}>{d(slot.kind)}</Badge>
                  </CardTitle>
                  <CardDescription className="flex items-center justify-between gap-2 [overflow-wrap:anywhere]">
                    <bdi>{slot.branch_name}</bdi>
                    <ChevronRight aria-hidden className="size-4 shrink-0 rtl:rotate-180" />
                  </CardDescription>
                </CardHeader>
                <CardContent className="flex flex-wrap items-center gap-x-4 gap-y-2 text-sm">
                  <span>
                    {t("booked")}{" "}
                    <bdi dir="ltr">
                      {f.number(slot.booked)} / {f.number(slot.effective_capacity)}
                    </bdi>
                  </span>
                  <span>
                    {t("confirmed")} {f.number(slot.confirmed)}
                  </span>
                  <span>
                    {t("attended")} {f.number(slot.attended)}
                  </span>
                  {slot.call ? <Badge tone="warning">{t("call", { count: slot.call })}</Badge> : null}
                </CardContent>
              </Card>
            </AppLink>
          </li>
        ))}
      </ul>
    </div>
  );
}
