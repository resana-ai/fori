"use server";

import { getTranslations } from "next-intl/server";
import type { ActionResult } from "@/lib/action-result";
import { idempotency, settle, text } from "@/lib/actions";
import { api } from "@/lib/api/client";

export async function completeTask(form: FormData): Promise<ActionResult> {
  const t = await getTranslations("tasks.toast");
  const result = await (
    await api()
  ).POST("/v1/tasks/{task_id}/complete", {
    params: { path: { task_id: text(form, "task_id") ?? "" } },
    headers: idempotency(form),
    body: { note: text(form, "note") ?? null },
  });
  return settle(result, t("done"));
}

export async function snoozeTask(form: FormData): Promise<ActionResult> {
  const t = await getTranslations("tasks.toast");
  const result = await (
    await api()
  ).POST("/v1/tasks/{task_id}/snooze", {
    params: { path: { task_id: text(form, "task_id") ?? "" } },
    headers: idempotency(form),
  });
  return settle(result, t("snoozed"));
}
