"use client";

import { Button } from "@resana/ui/button";
import { Input } from "@resana/ui/input";
import { NativeSelect } from "@resana/ui/select";
import { CalendarPlus, Check, Clock3, Pencil, RotateCw, Trash2 } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { type FormEvent, useEffect, useRef, useState, useTransition } from "react";
import { TimeField } from "@/components/date-time";
import type { components } from "@/lib/api/schema";
import { saveCapacity } from "@/lib/capacity-actions";
import { formatter } from "@/lib/format";
import { latin } from "@/lib/form";

type Plan = components["schemas"]["CapacityTemplatesOut"];
type Entry = components["schemas"]["CapacityTemplateIn"];
type Session = { version: number; index: number; entries: Entry[] };
type Preview = { change: "remove" | "update"; entry: Entry; entries: Entry[] };
const DAYS = [0, 1, 2, 3, 4, 5, 6] as const;
const KINDS = ["group_interview", "trial_shift"] as const;

function integer(data: FormData, name: string) {
  const raw = latin(String(data.get(name) ?? ""));
  return /^\d+$/.test(raw) ? Number(raw) : NaN;
}

function Details({ entry }: { entry: Entry }) {
  const t = useTranslations("branches.plan");
  const kinds = useTranslations("dashboard.kinds");
  const f = formatter(useLocale());
  return (
    <div className="grid min-w-0 gap-1 text-sm leading-6">
      <p className="flex flex-wrap items-center gap-x-2 font-medium">
        {kinds(entry.kind)}
        <span className="inline-flex items-center gap-1">
          <Clock3 aria-hidden className="size-4 text-muted" />
          <bdi dir="ltr">{f.digits(entry.start)}</bdi>
        </span>
        {!entry.active && <span className="text-muted">{t("paused")}</span>}
      </p>
      <p>{f.list(entry.weekdays.map((day) => t(`days${day}`)))}</p>
      <p className="text-muted">
        {t("slot", { minutes: f.number(entry.duration_min), seats: f.number(entry.capacity) })}
      </p>
      {entry.kind === "trial_shift" && entry.trial_pay != null && (
        <p>
          {t("pay")} · {f.number(entry.trial_pay)}
        </p>
      )}
      {!!entry.host_user_ids?.length && <p>{t("hosts", { n: f.number(entry.host_user_ids.length) })}</p>}
      {entry.overbook_cap != null && <p>{t("limit", { n: f.digits(entry.overbook_cap) })}</p>}
    </div>
  );
}

export function CapacityEditor({ branch, version, plan }: { branch: string; version: number; plan: Plan }) {
  const t = useTranslations("branches.plan");
  const kinds = useTranslations("dashboard.kinds");
  const kindLabel = useTranslations("branches");
  const f = formatter(useLocale());
  const [session, setSession] = useState<Session | null>(null);
  const [kind, setKind] = useState<Entry["kind"]>("group_interview");
  const [preview, setPreview] = useState<Preview | null>(null);
  const [problem, setProblem] = useState<string>("");
  const [saved, setSaved] = useState("");
  const [blocked, setBlocked] = useState(false);
  const [pending, run] = useTransition();
  const focus = useRef<HTMLDivElement>(null);
  const opener = useRef<string | null>(null);
  const controls = useRef<HTMLDivElement>(null);
  const stale = session !== null && (session.version !== version || blocked);
  const current = session?.entries[session.index];
  const entries = plan.items.map(
    ({ kind, weekdays, start, duration_min, capacity, host_user_ids, overbook_cap, trial_pay, active }) => {
      if (kind !== "trial_shift" && kind !== "group_interview") throw new Error("Unsupported capacity kind");
      return {
        kind,
        weekdays,
        start,
        duration_min,
        capacity,
        host_user_ids,
        overbook_cap,
        trial_pay,
        active,
      } satisfies Entry;
    },
  );
  useEffect(() => {
    if (session) {
      focus.current?.focus();
    } else if (opener.current) {
      const preferred = controls.current?.querySelector<HTMLElement>(`[data-capacity-action="${opener.current}"]`);
      const fallback = controls.current?.querySelector<HTMLElement>("button");
      (saved ? controls.current?.querySelector<HTMLElement>("[role=status]") : (preferred ?? fallback))?.focus();
      opener.current = null;
    }
  }, [session, preview, problem, saved]);
  function edit(button: HTMLButtonElement, index: number, remove = false) {
    // Freeze every row together with the version. Refreshing server props must
    // never silently rebase a reviewed replacement onto a different schedule.
    opener.current = button.dataset.capacityAction ?? null;
    setKind(entries[index]?.kind ?? "group_interview");
    setSession({ entries, index, version });
    setPreview(
      remove ? { change: "remove", entry: entries[index]!, entries: entries.filter((_, i) => i !== index) } : null,
    );
    setProblem("");
    setSaved("");
    setBlocked(false);
  }
  function cancel() {
    setSession(null);
    setPreview(null);
    setProblem("");
    setBlocked(false);
  }
  function review(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!session || stale || pending || preview) return;
    const data = new FormData(event.currentTarget);
    const weekdays = data.getAll("days").map(Number);
    const duration_min = integer(data, "duration");
    const capacity = integer(data, "seats");
    const trial_pay = kind === "trial_shift" ? integer(data, "pay") : null;
    if (!weekdays.length) return setProblem(t("missingDays"));
    if (!(duration_min >= 15 && duration_min <= 600)) return setProblem(t("invalidDuration"));
    if (!(capacity >= 1 && capacity <= 50)) return setProblem(t("invalidSeats"));
    if (trial_pay !== null && !(trial_pay >= 0 && trial_pay <= 10 ** 14)) return setProblem(t("invalidPay"));
    const start = String(data.get("start"));
    const active = data.has("active");
    if (
      active &&
      session.entries.some(
        (other, i) =>
          i !== session.index &&
          other.active &&
          start === other.start &&
          weekdays.some((day) => other.weekdays.includes(day)),
      )
    )
      return setProblem(t("duplicate"));
    const entry: Entry = { ...current, kind, weekdays, start, duration_min, capacity, trial_pay, active };
    const next = [...session.entries];
    next[session.index] = entry;
    setProblem("");
    setPreview({ change: "update", entry, entries: next });
  }
  function confirm() {
    if (!preview || !session || stale || pending || !plan.editable) return;
    run(async () => {
      try {
        const result = await saveCapacity(branch, session.version, preview.entries);
        if (!result.ok) {
          setProblem(t(result.error.status === 412 ? "stale" : result.error.status === 403 ? "restricted" : "failure"));
          setBlocked(true);
          return;
        }
        if (result.data)
          setSaved(t("saved", { created: f.number(result.data.created), retired: f.number(result.data.retired) }));
        cancel();
      } catch {
        setProblem(t("failure"));
        setBlocked(true);
      }
    });
  }
  if (session && plan.editable)
    return (
      <div className="grid gap-4 text-sm">
        <div ref={focus} tabIndex={-1} className="scroll-mt-24 outline-none">
          <h3 className="font-semibold">
            {preview ? t(preview.change === "remove" ? "removeTitle" : "reviewTitle") : t(current ? "edit" : "add")}
          </h3>
          {(stale || problem) && (
            <p role="alert" className="mt-2 leading-6 text-danger-fg">
              {problem || t("stale")}
            </p>
          )}
        </div>
        {stale ? (
          <Button variant="outline" onClick={() => window.location.reload()}>
            <RotateCw aria-hidden />
            {t("reload")}
          </Button>
        ) : (
          <>
            <form onSubmit={review} hidden={!!preview} onChange={() => setProblem("")}>
              <div className="grid min-w-0 gap-4">
                <label className="grid gap-1">
                  {kindLabel("kind")}
                  <NativeSelect value={kind} onChange={(e) => setKind(e.target.value as Entry["kind"])}>
                    {KINDS.map((k) => (
                      <option key={k} value={k}>
                        {kinds(k)}
                      </option>
                    ))}
                  </NativeSelect>
                </label>
                <fieldset className="min-w-0">
                  <legend>{t("days")}</legend>
                  <div className="mt-2 grid grid-cols-2 gap-1 sm:grid-cols-3">
                    {DAYS.map((d) => (
                      <label
                        key={d}
                        className="flex min-h-11 cursor-pointer items-center gap-2 rounded-control border border-line px-2 has-checked:border-fg has-checked:bg-surface-2"
                      >
                        <input
                          type="checkbox"
                          name="days"
                          value={d}
                          defaultChecked={current?.weekdays.includes(d)}
                          className="size-4 shrink-0 accent-fg"
                        />
                        {t(`days${d}`)}
                      </label>
                    ))}
                  </div>
                </fieldset>
                <fieldset className="min-w-0">
                  <legend className="mb-1">{t("time")}</legend>
                  <TimeField required name="start" defaultValue={current?.start ?? "09:00"} />
                </fieldset>
                <div className="grid items-end gap-3 sm:grid-cols-2">
                  <label className="grid gap-1">
                    {t("duration")}
                    <Input
                      name="duration"
                      required
                      inputMode="numeric"
                      defaultValue={f.digits(current?.duration_min ?? 45)}
                    />
                  </label>
                  <label className="grid gap-1">
                    {t("seats")}
                    <Input name="seats" required inputMode="numeric" defaultValue={f.digits(current?.capacity ?? 4)} />
                  </label>
                </div>
                <div hidden={kind !== "trial_shift"}>
                  <label className="grid gap-1">
                    {t("pay")}
                    <Input
                      name="pay"
                      inputMode="numeric"
                      required={kind === "trial_shift"}
                      defaultValue={current?.trial_pay == null ? "" : f.number(current.trial_pay)}
                    />
                  </label>
                </div>
                <label className="flex min-h-11 cursor-pointer items-center gap-2">
                  <input
                    type="checkbox"
                    className="size-4 shrink-0 accent-fg"
                    name="active"
                    defaultChecked={current?.active ?? true}
                  />
                  {t("active")}
                </label>
                <div className="flex flex-wrap items-center gap-2">
                  <Button type="submit">{t("review")}</Button>
                  <Button variant="ghost" onClick={cancel}>
                    {t("cancel")}
                  </Button>
                </div>
              </div>
            </form>
            {preview && (
              <>
                <Details entry={preview.entry} />
                <p className="leading-6 text-muted">{t("consequence")}</p>
                <div className="flex flex-wrap items-center gap-2">
                  <Button
                    loading={pending}
                    variant={preview.change === "remove" ? "danger" : "primary"}
                    onClick={confirm}
                  >
                    {t(preview.change === "remove" ? "removeConfirm" : "save")}
                  </Button>
                  {preview.change !== "remove" && (
                    <Button disabled={pending} variant="outline" onClick={() => setPreview(null)}>
                      {t("back")}
                    </Button>
                  )}
                  <Button disabled={pending} variant="ghost" onClick={cancel}>
                    {t("cancel")}
                  </Button>
                </div>
              </>
            )}
          </>
        )}
      </div>
    );
  return (
    <div ref={controls} className="grid gap-4">
      {saved && (
        <p role="status" tabIndex={-1} className="flex items-start gap-2 text-sm leading-6">
          <Check className="mt-1 size-4 shrink-0" aria-hidden />
          {saved}
        </p>
      )}
      {!entries.length && <p className="text-sm leading-6 text-muted">{t(plan.editable ? "emptyPlan" : "readOnly")}</p>}
      {plan.editable && entries.length < 40 && (
        <Button
          data-capacity-action="new"
          className="w-fit"
          variant={entries.length ? "outline" : "primary"}
          onClick={(e) => edit(e.currentTarget, entries.length)}
        >
          <CalendarPlus aria-hidden />
          {t("add")}
        </Button>
      )}
      {entries.map((entry, i) => (
        <div className="grid min-w-0 gap-2 border-t border-line pt-4" key={plan.items[i]!.id}>
          <Details entry={entry} />
          {plan.editable && (
            <div className="flex flex-wrap items-center gap-2">
              <Button data-capacity-action={`edit-${i}`} variant="outline" onClick={(e) => edit(e.currentTarget, i)}>
                <Pencil aria-hidden />
                {t("edit")}
              </Button>
              <Button
                data-capacity-action={`remove-${i}`}
                variant="danger-ghost"
                onClick={(e) => edit(e.currentTarget, i, true)}
              >
                <Trash2 aria-hidden />
                {t("remove")}
              </Button>
            </div>
          )}
        </div>
      ))}
    </div>
  );
}
