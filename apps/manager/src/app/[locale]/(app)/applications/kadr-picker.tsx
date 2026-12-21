"use client";

import { Button } from "@resana/ui/button";
import { Field } from "@resana/ui/field";
import { Input } from "@resana/ui/input";
import { NativeSelect } from "@resana/ui/select";
import { ChevronLeft, ChevronRight, RotateCcw, Search } from "lucide-react";
import { useTranslations } from "next-intl";
import { useState, useTransition } from "react";
import { ActionButton } from "@/components/action-form";
import type { components } from "@/lib/api/schema";
import { searchKadrJobs, transferToKadr } from "./actions";

type Jobs = components["schemas"]["KadrJobPage"];
type Page = { jobs: Jobs | null; query: string; cursors: (string | null)[]; error?: string };

export function KadrPicker({ id, initial }: { id: string; initial: Jobs | null }) {
  const t = useTranslations("applications");
  const [typed, setTyped] = useState("");
  const [page, setPage] = useState<Page>({ jobs: initial, query: "", cursors: [null] });
  const [selected, setSelected] = useState("");
  const [pending, start] = useTransition();
  const current = typed.trim() === page.query && !pending;
  const jobs = current ? (page.jobs?.items ?? []) : [];
  const chosen = jobs.find((row) => row.id === selected);
  const following = page.jobs?.next_cursor;
  function load(query: string, cursors: (string | null)[]) {
    setSelected("");
    start(async () => {
      const result = await searchKadrJobs(id, query, cursors.at(-1) ?? null);
      if (result.ok && result.data) setPage({ jobs: result.data, query, cursors });
      else setPage({ jobs: null, query, cursors: [null], error: result.ok ? t("kadrOffline") : result.error.title });
    });
  }
  function label(job: Jobs["items"][number]) {
    return [job.title, job.city, job.status === "paused" ? t("kadrPaused") : ""].filter(Boolean).join(" · ");
  }
  return (
    <div className="grid min-w-0 gap-3" aria-busy={pending}>
      <form
        role="search"
        aria-label={t("kadrTitle")}
        className="flex min-w-0 items-end gap-2"
        onSubmit={(event) => {
          event.preventDefault();
          load(typed.trim(), [null]);
        }}
      >
        <div className="min-w-0 flex-1">
          <Field label={t("kadrSearchLabel")}>
            <Input
              type="search"
              autoComplete="off"
              maxLength={100}
              value={typed}
              disabled={pending}
              onChange={(event) => {
                setTyped(event.target.value);
                setSelected("");
              }}
            />
          </Field>
        </div>
        <Button type="submit" variant="outline" disabled={pending}>
          <Search aria-hidden /> {t("kadrSearch")}
        </Button>
      </form>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p role="status" className="text-sm text-muted">
          {pending
            ? t("kadrSearching")
            : !current
              ? t("kadrSubmitQuery")
              : !page.jobs
                ? (page.error ?? t("kadrOffline"))
                : !jobs.length
                  ? t(page.query ? "kadrNone" : "kadrEmpty")
                  : t("kadrPage", { page: page.cursors.length, count: jobs.length })}
        </p>
        {typed || !page.jobs || page.cursors.length > 1 ? (
          <Button
            type="button"
            variant="ghost"
            disabled={pending}
            onClick={() => {
              setTyped("");
              load("", [null]);
            }}
          >
            <RotateCcw aria-hidden /> {t("kadrReset")}
          </Button>
        ) : null}
      </div>
      {jobs.length > 0 ? (
        <>
          <Field label={t("kadrJob")}>
            <NativeSelect value={selected} onChange={(event) => setSelected(event.target.value)}>
              <option value="">{t("kadrChoose")}</option>
              {jobs.map((job) => (
                <option key={job.id} value={job.id}>
                  {label(job)}
                </option>
              ))}
            </NativeSelect>
          </Field>
          {page.cursors.length > 1 || following ? (
            <nav aria-label={t("kadrJob")} className="flex flex-wrap justify-between gap-2">
              <Button
                type="button"
                variant="outline"
                disabled={page.cursors.length === 1}
                onClick={() => load(page.query, page.cursors.slice(0, -1))}
              >
                <ChevronLeft aria-hidden className="rtl:rotate-180" /> {t("kadrPrevious")}
              </Button>
              <Button
                type="button"
                variant="outline"
                disabled={!following}
                onClick={() => {
                  if (following) load(page.query, [...page.cursors, following]);
                }}
              >
                {t("kadrNext")} <ChevronRight aria-hidden className="rtl:rotate-180" />
              </Button>
            </nav>
          ) : null}
          <p className="text-sm text-muted">{t("kadrConsent")}</p>
          {chosen ? <bdi className="break-words font-medium">{label(chosen)}</bdi> : null}
          <ActionButton
            action={transferToKadr}
            key={chosen?.id ?? "choose"}
            variant="outline"
            fields={{ application_id: id, job_id: chosen?.id ?? "" }}
            disabled={!chosen}
            confirm={{
              title: t("kadrConfirm"),
              description: (
                <>
                  <bdi>{chosen ? label(chosen) : ""}</bdi>
                  <br />
                  {t("kadrConsent")}
                </>
              ),
              label: t("kadrSend"),
            }}
          >
            {t("kadrSend")}
          </ActionButton>
        </>
      ) : null}
    </div>
  );
}
