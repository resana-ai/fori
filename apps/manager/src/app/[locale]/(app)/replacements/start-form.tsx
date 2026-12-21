"use client";

import { Field } from "@resana/ui/field";
import { useTranslations } from "next-intl";
import { ActionForm, SubmitButton } from "@/components/action-form";
import { DateField } from "@/components/date-time";
import { startReplacement } from "./actions";

export interface Seat {
  value: string;
  label: string;
}

/** Look for a person for a seat nobody left, but that is still missing. */
export function StartForm({ seats, tomorrow }: { seats: Seat[]; tomorrow: string }) {
  const t = useTranslations("replacements");
  return (
    <ActionForm
      action={startReplacement}
      aria-label={t("startTitle")}
      className="grid gap-4 sm:grid-cols-[2fr_1fr_auto]"
    >
      <Field label={t("seat")}>
        <select
          name="seat"
          required
          className="h-10 w-full rounded-control border border-line bg-surface px-3 text-sm text-fg outline-none focus-visible:outline-2 focus-visible:outline-ring"
        >
          {seats.map((seat) => (
            <option key={seat.value} value={seat.value}>
              {seat.label}
            </option>
          ))}
        </select>
      </Field>
      <Field label={t("startDate")}>
        <DateField name="start_date" min={tomorrow} defaultValue={tomorrow} clearable={false} />
      </Field>
      <SubmitButton className="self-end">{t("startSubmit")}</SubmitButton>
    </ActionForm>
  );
}
