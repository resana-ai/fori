"use client";

import { Badge } from "@resana/ui/badge";
import { Button } from "@resana/ui/button";
import { Field } from "@resana/ui/field";
import { Input } from "@resana/ui/input";
import { localizeDigits } from "@resana/ui/format";
import { ShieldCheck, Send } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";
import { ActionForm, SubmitButton } from "@/components/action-form";
import { sendOffers } from "./actions";

export interface Draft {
  id: string;
  name: string;
  phone: string;
  branch: string;
  role: string;
  shift: string;
  pay: string;
  start: string;
  review: {
    revision: string;
    text: string;
    notice: string | null;
    available: boolean;
    channels: ("sms" | "bale" | "telegram")[];
    response_hours: number;
  };
}

/** Only checked, unchanged previews are posted. A refreshed draft must be reviewed again. */
export function SendForm({
  drafts,
  requestId,
  expectedApprovals,
}: {
  drafts: Draft[];
  requestId?: string;
  expectedApprovals?: number;
}) {
  const review = useTranslations("agentActions");
  const first = !!requestId && expectedApprovals === 0;
  const t = useTranslations("offers");
  const locale = useLocale() === "en" ? "en" : "fa";
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  const [challenge, setChallenge] = useState<string | null>(null);
  const toggle = (revision: string) => {
    setChallenge(null);
    setChosen((current) => {
      const next = new Set(current);
      if (next.has(revision)) next.delete(revision);
      else next.add(revision);
      return next;
    });
  };
  const selection = drafts.filter((d) => chosen.has(d.review.revision));
  return (
    <ActionForm
      action={sendOffers}
      onSuccess={({ data }) => {
        setChallenge(data?.challenge ?? null);
        if (!data?.challenge) setChosen(new Set());
      }}
      className="flex flex-col gap-4"
      aria-label={t("readyTitle")}
    >
      {requestId ? (
        <>
          <input type="hidden" name="action_id" value={requestId} />
          {expectedApprovals !== undefined ? (
            <input type="hidden" name="expected_approvals" value={expectedApprovals} />
          ) : null}
          <p className="text-sm text-muted">{t("batchReview", { count: drafts.length })}</p>
        </>
      ) : null}
      <input type="hidden" name="expected_count" value={selection.length} />
      <ul className="divide-y divide-line">
        {drafts.map((d) => {
          const review = d.review;
          const allowed = review.available && !!review.notice && review.channels.length > 0;
          const checked = chosen.has(review.revision);
          return (
            <li key={d.id} className="grid min-w-0 gap-3 py-4 first:pt-0 [overflow-wrap:anywhere]">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-semibold">
                  <bdi>{d.name}</bdi>{" "}
                  <bdi className="text-muted" dir="ltr">
                    …{localizeDigits(d.phone, locale)}
                  </bdi>
                </span>
                <span className="text-sm text-muted">
                  {d.role} · {d.branch} · {d.shift}
                </span>
                <Badge tone="neutral">{d.pay}</Badge>
                <Badge tone="info">
                  {t("start")} · {d.start}
                </Badge>
              </div>
              <div className="flex flex-wrap items-center gap-3 text-sm">
                {review.notice ? (
                  <span className="inline-flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
                    <ShieldCheck className="size-4 shrink-0" aria-hidden />
                    {t("notice")}{" "}
                    <bdi className="text-xs text-muted" dir="ltr">
                      {review.notice}
                    </bdi>
                  </span>
                ) : (
                  <Badge tone="warning">{t("missingNotice")}</Badge>
                )}
                {review.channels.length > 0 ? (
                  review.channels.map((channel) => (
                    <Badge key={channel} tone="neutral">
                      {t(`channels.${channel}`)}
                    </Badge>
                  ))
                ) : (
                  <Badge tone="warning">{t("noContact")}</Badge>
                )}
              </div>
              <figure className="grid min-w-0 gap-2 rounded-lg bg-surface-2 p-4 text-sm">
                <figcaption className="font-medium">{t("preview")}</figcaption>
                <blockquote dir="rtl" lang="fa" className="whitespace-pre-line leading-7">
                  {review.text}
                </blockquote>
                <p className="text-xs leading-5 text-muted">{t("deadline", { hours: review.response_hours })}</p>
              </figure>
              {allowed ? (
                <label className="flex min-h-11 cursor-pointer items-center gap-3 text-sm font-medium">
                  <input
                    type="checkbox"
                    name="offer_ids"
                    value={d.id}
                    checked={checked}
                    onChange={() => toggle(review.revision)}
                    disabled={!checked && selection.length >= 100}
                    className="size-5 shrink-0 accent-[var(--color-product)]"
                  />
                  <input type="hidden" name={`review:${d.id}`} value={review.revision} />
                  {t("select", { name: d.name })}
                </label>
              ) : (
                <p role="status" className="text-sm text-muted">
                  {t("cannotSend")}
                </p>
              )}
            </li>
          );
        })}
      </ul>
      {drafts.length > 1 ? <p className="text-sm text-muted">{t("sendHint")}</p> : null}
      {challenge ? (
        <div className="flex flex-wrap items-end gap-3">
          <input type="hidden" name="step_up_otp_id" value={challenge} />
          <Field label={t("otp")} hint={t("sentCode")}>
            <Input name="step_up_code" inputMode="numeric" autoComplete="one-time-code" maxLength={8} required ltr />
          </Field>
          <Button variant="ghost" onClick={() => setChallenge(null)}>
            {t("change")}
          </Button>
        </div>
      ) : null}
      <SubmitButton
        disabled={selection.length === 0 || (!!requestId && selection.length !== drafts.length)}
        className="self-start"
      >
        {first ? <ShieldCheck aria-hidden /> : <Send aria-hidden />}{" "}
        {first
          ? review("firstButton")
          : selection.length > 20 && !challenge
            ? t("requestCode")
            : selection.length === 0
              ? t("sendSelected")
              : t("send", { count: selection.length })}
      </SubmitButton>
    </ActionForm>
  );
}
