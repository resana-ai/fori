"use client";

import { Field } from "@resana/ui/field";
import { Textarea } from "@resana/ui/input";
import { NativeSelect } from "@resana/ui/select";
import { ChevronDown, Clock3, FileSignature, CalendarCheck2, UserRoundX } from "lucide-react";
import { useTranslations } from "next-intl";
import { useState } from "react";
import { ActionButton, ActionForm, SubmitButton } from "@/components/action-form";
import { decide } from "./actions";

const REASONS = ["skills_in_interview", "shift_mismatch", "withdrew_in_session", "trial_no_show", "other"] as const;

/** offer / trial / hold with one tap; reject needs a reason from the closed list (and a note for «other»). */
export function DecisionPanel({ applicationId }: { applicationId: string }) {
  const t = useTranslations("applications.decide");
  const [reason, setReason] = useState<string>("skills_in_interview");
  const fields = { application_id: applicationId };
  return (
    <div className="flex flex-col gap-4">
      <div className="grid gap-2 sm:grid-cols-3">
        <ActionButton action={decide} fields={{ ...fields, type: "offer" }}>
          <FileSignature aria-hidden /> {t("draftOffer")}
        </ActionButton>
        <ActionButton variant="outline" action={decide} fields={{ ...fields, type: "trial" }}>
          <CalendarCheck2 aria-hidden /> {t("trial")}
        </ActionButton>
        <ActionButton variant="outline" action={decide} fields={{ ...fields, type: "hold" }}>
          <Clock3 aria-hidden /> {t("hold")}
        </ActionButton>
      </div>
      <details className="group">
        <summary className="flex cursor-pointer items-center gap-2 py-1 text-sm font-medium text-danger-fg">
          <UserRoundX className="size-4" /> {t("reject")}
          <ChevronDown className="ms-auto size-4 group-open:rotate-180" />
        </summary>
        <ActionForm
          action={decide}
          className="flex flex-col gap-3 rounded-lg border border-line p-3"
          aria-label={t("reject")}
        >
          <input type="hidden" name="application_id" value={applicationId} />
          <input type="hidden" name="type" value="reject" />
          <Field label={t("reason")}>
            <NativeSelect name="reason_code" value={reason} onChange={(event) => setReason(event.target.value)}>
              {REASONS.map((code) => (
                <option key={code} value={code}>
                  {t(`reasons.${code}`)}
                </option>
              ))}
            </NativeSelect>
          </Field>
          <Field label={t("note")} optional={reason !== "other"} required={reason === "other"}>
            <Textarea name="note" rows={2} required={reason === "other"} />
          </Field>
          <p className="text-xs text-muted">{t("rejectHint")}</p>
          <SubmitButton variant="danger" className="self-start">
            {t("reject")}
          </SubmitButton>
        </ActionForm>
      </details>
    </div>
  );
}
