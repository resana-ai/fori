"use server";

import { getTranslations } from "next-intl/server";
import type { ActionResult } from "@/lib/action-result";
import { idempotency, settle, text } from "@/lib/actions";
import { api } from "@/lib/api/client";

type Template = "address" | "documents" | "time" | "thanks";

export async function reply(form: FormData): Promise<ActionResult> {
  const t = await getTranslations("inbox.toast");
  const template = text(form, "template") as Template | undefined;
  const result = await (
    await api()
  ).POST("/v1/inbox/{thread_id}/replies", {
    params: { path: { thread_id: text(form, "thread_id") ?? "" } },
    headers: idempotency(form),
    body: { text: text(form, "text") ?? null, template: template ?? null },
  });
  return settle(result, t("replied"));
}

export async function closeThread(form: FormData): Promise<ActionResult> {
  const t = await getTranslations("inbox.toast");
  const result = await (
    await api()
  ).POST("/v1/inbox/{thread_id}/close", {
    params: { path: { thread_id: text(form, "thread_id") ?? "" } },
    headers: idempotency(form),
  });
  return settle(result, t("closed"));
}
