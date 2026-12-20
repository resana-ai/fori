/** @jsxImportSource hono/jsx */
"use no memo";
import { Field, Input, DateField } from "@/mobile/parts";
import { getTranslations } from "next-intl/server";
import type { Opening } from "@/lib/types";

export const AGE_BANDS = ["adult", "young_worker", "under_15"] as const;
export const CHECKBOX = "size-5 shrink-0 accent-[var(--color-product)]";

/** Answers to start from: a first application has none, "fix my answer" has the current ones. */
export interface AnswerValues {
  branch_prefs?: string[];
  shifts?: string[];
  answers?: Record<string, string | number>;
}

export async function AgeField({ initial }: { initial?: string | number }) {
  const t = await getTranslations("apply");
  return (
    <fieldset className="flex flex-col gap-2" data-age-selector>
      <legend className="mb-1 text-sm font-medium">{t("age")}</legend>
      {AGE_BANDS.map((band) => (
        <label key={band} className="flex items-center gap-3">
          <input
            type="radio"
            name="legal_age_band"
            value={band}
            required
            checked={initial === band}
            className={CHECKBOX}
          />
          <span>{t(`ages.${band}`)}</span>
        </label>
      ))}
    </fieldset>
  );
}

/** An ad's questions (branches, shifts, coverage, age, experience, start date), pre-filled. */
export async function QuestionFields({
  questions,
  values,
  defaultBranch,
}: {
  questions: NonNullable<Opening["questions"]>;
  values?: AnswerValues;
  defaultBranch?: string;
}) {
  const t = await getTranslations("apply");
  const answer = (id: string) => values?.answers?.[id];
  const branches = values?.branch_prefs ?? (defaultBranch ? [defaultBranch] : []);
  const coverage = answer("shift_coverage");
  const start = answer("earliest_start");
  const documents = new Map(questions.documents_to_declare?.map((doc) => [doc.type, doc.label]));
  const prompts = [
    ...Array.from(documents, ([kind, label]) => ({
      id: "document:" + kind,
      question: t("documentQuestion", {
        document: t.has("documentNames." + kind) ? t("documentNames." + kind) : label,
      }),
      options: ["have", "getting", "no"],
    })),
    ...(questions.custom ?? []).map(({ key, question }) => ({ id: key, question, options: ["yes", "no"] })),
  ];
  return (
    <>
      <fieldset className="flex flex-col gap-2">
        <legend className="mb-1 text-sm font-medium">{t("branches", { max: questions.max_branch_choices })}</legend>
        {questions.branches.map((b) => (
          <label key={b.branch_id} className="flex items-center gap-3">
            <input
              type="checkbox"
              name="branch_prefs"
              value={b.branch_id}
              checked={branches.includes(b.branch_id)}
              className={CHECKBOX}
            />
            <span>
              {b.name} {b.district ? <span className="text-muted">— {b.district}</span> : null}
            </span>
          </label>
        ))}
      </fieldset>
      <fieldset className="flex flex-col gap-2" data-shift-choices>
        <legend className="mb-1 text-sm font-medium">{t("shifts")}</legend>
        {questions.shifts.some((s) => s.includes_night_hours) ? (
          <p className="text-sm text-muted" data-day-only>
            {questions.shifts.every((s) => s.includes_night_hours) ? t("noDayShifts") : t("dayShifts")}
          </p>
        ) : null}
        {questions.shifts.map((s) => (
          <label key={s.key} data-night={s.includes_night_hours} className="flex items-center gap-3">
            <input
              type="checkbox"
              name="shifts"
              value={s.key}
              checked={values?.shifts?.includes(s.key)}
              className={CHECKBOX}
            />
            <span>
              {s.label} {s.includes_night_hours ? <span className="text-xs text-muted">({t("night")})</span> : null}
            </span>
          </label>
        ))}
      </fieldset>
      {questions.ask_shift_count ? (
        <Field icon="number" label={t("coverage")} hint={t("coverageHint")} required>
          <Input
            name="shift_coverage"
            inputMode="numeric"
            required
            value={coverage == null ? undefined : String(coverage)}
            className="w-24"
            ltr
          />
        </Field>
      ) : null}
      {questions.experience_bands.length > 0 ? (
        <fieldset className="flex flex-col gap-2">
          <legend className="mb-1 text-sm font-medium">{t("experience")}</legend>
          {questions.experience_bands.map((band) => (
            <label key={band} className="flex items-center gap-3">
              <input
                type="radio"
                name="experience"
                value={band}
                checked={answer("experience_same_role") === band}
                className={CHECKBOX}
              />
              <span>{t.has(`experiences.${band}`) ? t(`experiences.${band}`) : band}</span>
            </label>
          ))}
        </fieldset>
      ) : null}
      {prompts.map(({ id, question, options }) => (
        <fieldset key={id} className="flex flex-col gap-1">
          <legend className="mb-1 text-sm font-medium">
            <bdi>{question}</bdi>
          </legend>
          {options.map((value) => (
            <label key={value} className="flex min-h-11 items-center gap-3">
              <input type="radio" name={id} value={value} checked={answer(id) === value} className={CHECKBOX} />
              <span>{t("choices." + value)}</span>
            </label>
          ))}
        </fieldset>
      ))}
      <DateField
        label={t("start")}
        hint={t("startHint")}
        name="earliest_start"
        initial={typeof start === "string" ? start : undefined}
      />
    </>
  );
}
