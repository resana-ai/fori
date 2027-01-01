"use client";

import { PlatformIcon } from "@resana/ui/platform-icon";
import { Card, CardContent, CardHeader, CardTitle } from "@resana/ui/card";
import { CheckboxField } from "@resana/ui/checkbox";
import { Field } from "@resana/ui/field";
import { Input, Textarea } from "@resana/ui/input";
import { NativeSelect } from "@resana/ui/select";
import { Briefcase, Building2, Clock3, FolderOpen, HandCoins } from "lucide-react";
import { useTranslations } from "next-intl";
import { useId, useState } from "react";
import { Refine } from "@/components/refine";
import { ActionForm, SubmitButton, useFieldError } from "@/components/action-form";
import { TimeField } from "@/components/date-time";
import { PayNote } from "@/components/pay-note";
import { RecordPicker } from "@/components/record-picker";
import { useRouter } from "@/i18n/navigation";
import { findActiveBranches } from "@/lib/pickers";
import { createRequisition } from "./actions";

const DOCS = [
  "national_id_card",
  "health_card",
  "no_criminal_record",
  "education_certificate",
  "insurance_record",
  "work_permit",
];
const DEFAULT_ON = new Set(["resana", "own_channel", "board:divar", "qr"]);

type ChannelChoice = { channel: string; name: string; mode: string };

function PayField({ name }: { name: "pay_min" | "pay_max" }) {
  const t = useTranslations("requisitions.form");
  const required = name === "pay_min";
  const error = useFieldError(name);
  return (
    <Field
      label={t(required ? "payMin" : "payMax")}
      hint={t("toman")}
      error={error}
      required={required}
      optional={!required}
    >
      <Input name={name} inputMode="numeric" required={required} ltr />
    </Field>
  );
}

function ShiftFields({ index }: { index: number }) {
  const t = useTranslations("requisitions.form");
  const required = index === 0;
  const name = `shift_${index}_name`;
  const start = `shift_${index}_start`;
  const end = `shift_${index}_end`;
  const nameError = useFieldError(name);
  const startError = useFieldError(start);
  const endError = useFieldError(end);
  return (
    <div className="grid gap-3 md:grid-cols-3">
      <Field label={t("shiftName")} required={required} optional={!required} error={nameError}>
        <Input name={name} required={required} defaultValue={required ? t("morning") : ""} />
      </Field>
      <Field label={t("start")} error={startError}>
        <TimeField name={start} defaultValue={required ? "07:00" : ""} required={required} />
      </Field>
      <Field label={t("end")} error={endError}>
        <TimeField name={end} defaultValue={required ? "15:00" : ""} required={required} />
      </Field>
    </div>
  );
}

function MinimumShifts() {
  const t = useTranslations("requisitions.form");
  const error = useFieldError("min_shifts");
  return (
    <Field label={t("minShifts")} hint={t("minShiftsHint")} optional error={error}>
      <Input name="min_shifts" inputMode="numeric" className="w-32" ltr />
    </Field>
  );
}

function Headcount({ branch }: { branch: { id: string; name: string } }) {
  const t = useTranslations("requisitions.form");
  const name = `headcount_${branch.id}`;
  const error = useFieldError(name);
  const description = useId();
  return (
    <>
      <Input
        name={name}
        aria-label={t("headcountOf", { branch: branch.name })}
        aria-invalid={!!error}
        aria-describedby={error ? description : undefined}
        inputMode="numeric"
        defaultValue="1"
        className="w-20"
        ltr
      />
      {error && (
        <p id={description} role="alert" className="text-sm text-danger-fg">
          {error}
        </p>
      )}
    </>
  );
}

/** One requisition for many branches: role, transparent pay, shifts, shares and channels. */
export function RequisitionForm({
  branches: first,
  total = first.length,
  channels,
}: {
  branches: { id: string; name: string }[];
  /** How many branches there are; the ones beyond the first page are found by name. */
  total?: number;
  channels: ChannelChoice[];
}) {
  const t = useTranslations("requisitions.form");
  const router = useRouter();
  const [added, setAdded] = useState<{ id: string; name: string }[]>([]);
  const [selected, setSelected] = useState<Record<string, boolean>>({});
  const branches = [...added, ...first.filter((b) => !added.some((a) => a.id === b.id))];
  // a job board is posted by the old Core's paired browser (companion) or, on Resana Core v2,
  // by a person with the guided text pack
  const isBoard = (c: ChannelChoice) =>
    c.channel.startsWith("board:") && (c.mode === "companion" || c.mode === "guided_manual");
  const direct = channels.filter((c) => !isBoard(c));
  const boards = channels.filter(isBoard);
  const automatic = boards.some((c) => c.mode === "companion");
  const label = (c: ChannelChoice) => (t.has(`channelNames.${c.channel}`) ? t(`channelNames.${c.channel}`) : c.name);
  const signed = (c: ChannelChoice) => (
    <span className="inline-flex items-center gap-2">
      <PlatformIcon name={c.channel.split(":").at(-1)} size={22} />
      {label(c)}
    </span>
  );
  const on = (c: ChannelChoice) => DEFAULT_ON.has(c.channel) || c.channel.startsWith("own_channel");
  return (
    <ActionForm
      action={createRequisition}
      onSuccess={(result) => router.push(`/requisitions/${result.data?.id ?? ""}` as never)}
      className="flex flex-col gap-6"
      aria-label={t("title")}
    >
      <Card>
        <CardHeader>
          <CardTitle icon={<Briefcase aria-hidden />}>{t("role")}</CardTitle>
        </CardHeader>
        <CardContent className="grid gap-4 md:grid-cols-2">
          <Field label={t("jobTitle")} required>
            <Input name="title" required minLength={2} maxLength={120} />
          </Field>
          <Field label={t("employment")}>
            <NativeSelect name="employment_type" defaultValue="part_time">
              {["full_time", "part_time", "seasonal", "temporary"].map((v) => (
                <option key={v} value={v}>
                  {t(`employmentTypes.${v}`)}
                </option>
              ))}
            </NativeSelect>
          </Field>
          <Field label={t("description")} optional className="md:col-span-2">
            <Textarea name="description" rows={3} maxLength={2000} />
          </Field>
          <div className="md:col-span-2">
            <Refine
              surface="job_description"
              field="Description of a branch job shown to applicants"
              actions={["clearer", "shorten", "inclusive", "friendly", "fix"]}
              target="description"
            />
          </div>
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle icon={<HandCoins aria-hidden />}>{t("pay")}</CardTitle>
        </CardHeader>
        <CardContent className="grid gap-4 md:grid-cols-4">
          <PayField name="pay_min" />
          <PayField name="pay_max" />
          <Field label={t("period")}>
            <NativeSelect name="pay_period" defaultValue="monthly">
              {["monthly", "daily", "hourly"].map((v) => (
                <option key={v} value={v}>
                  {t(`periods.${v}`)}
                </option>
              ))}
            </NativeSelect>
          </Field>
          <div className="flex items-end pb-2">
            <CheckboxField name="insurance" label={t("insurance")} defaultChecked />
          </div>
          <PayNote low="pay_min" high="pay_max" period="pay_period" />
          <Field label={t("basis")} hint={t("basisHint")} optional className="md:col-span-4">
            <Input name="pay_basis" maxLength={200} />
          </Field>
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle icon={<Clock3 aria-hidden />}>{t("shifts")}</CardTitle>
        </CardHeader>
        <CardContent className="flex flex-col gap-4">
          <ShiftFields index={0} />
          <ShiftFields index={1} />
          <MinimumShifts />
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle icon={<Building2 aria-hidden />}>{t("branches")}</CardTitle>
        </CardHeader>
        <CardContent className="flex flex-col gap-3">
          {total > first.length ? (
            <RecordPicker
              label={t("findBranch")}
              placeholder={t("findBranch")}
              search={findActiveBranches}
              keep={false}
              onPick={(b) => {
                if (!b) return;
                setSelected((all) => ({ ...all, [b.id]: true }));
                setAdded((all) => [{ id: b.id, name: b.label }, ...all.filter((a) => a.id !== b.id)]);
              }}
              className="max-w-sm"
            />
          ) : null}
          {branches.map((b) => (
            <div key={b.id} className="flex flex-wrap items-center gap-3">
              <CheckboxField
                name="branch_ids"
                value={b.id}
                label={b.name}
                checked={selected[b.id] ?? false}
                onCheckedChange={(value) => setSelected((all) => ({ ...all, [b.id]: value === true }))}
                className="min-w-48"
              />
              <Headcount branch={b} />
            </div>
          ))}
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle icon={<FolderOpen aria-hidden />}>{t("documentsAndChannels")}</CardTitle>
        </CardHeader>
        <CardContent className="grid gap-4 md:grid-cols-2">
          <fieldset className="flex flex-col gap-2">
            <legend className="mb-1 text-sm font-medium">{t("documents")}</legend>
            {DOCS.map((d) => (
              <CheckboxField key={d} name="documents" value={d} label={t(`docs.${d}`)} />
            ))}
          </fieldset>
          <fieldset className="flex flex-col gap-2">
            <legend className="mb-1 text-sm font-medium">{t("channels")}</legend>
            {direct.map((c) => (
              <CheckboxField
                key={c.channel}
                name="channels"
                value={c.channel}
                label={signed(c)}
                defaultChecked={on(c)}
              />
            ))}
          </fieldset>
          {boards.length > 0 ? (
            <fieldset className="flex flex-col gap-2 md:col-span-2">
              <legend className="text-sm font-medium">{t("jobBoards")}</legend>
              <p className="text-xs text-muted">{t(automatic ? "automaticBoard" : "guidedBoard")}</p>
              <div className="mt-1 grid grid-cols-2 gap-x-4 gap-y-2 sm:grid-cols-3 lg:grid-cols-4">
                {boards.map((c) => (
                  <CheckboxField
                    key={c.channel}
                    name="channels"
                    value={c.channel}
                    label={signed(c)}
                    defaultChecked={on(c)}
                  />
                ))}
              </div>
            </fieldset>
          ) : null}
        </CardContent>
      </Card>
      <p className="text-sm text-muted">{t("draftHint")}</p>
      <SubmitButton className="self-start">{t("submit")}</SubmitButton>
    </ActionForm>
  );
}
