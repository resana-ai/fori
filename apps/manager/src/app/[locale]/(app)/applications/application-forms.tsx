"use client";

import { Field } from "@resana/ui/field";
import { Textarea } from "@resana/ui/input";
import { useTranslations } from "next-intl";
import { ActionForm, SubmitButton } from "@/components/action-form";
import { addNote } from "./actions";

export function AddNoteForm({ id }: { id: string }) {
  const t = useTranslations("applications");
  return (
    <ActionForm action={addNote} reset className="flex flex-col gap-2" aria-label={t("addNote")}>
      <input type="hidden" name="application_id" value={id} />
      <Field label={t("addNote")}>
        <Textarea name="body" rows={2} required maxLength={1000} />
      </Field>
      <SubmitButton size="sm" variant="outline" className="self-start">
        {t("save")}
      </SubmitButton>
    </ActionForm>
  );
}
