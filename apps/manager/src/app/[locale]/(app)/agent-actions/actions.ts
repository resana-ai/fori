"use server";

import { refresh } from "next/cache";
import { getTranslations } from "next-intl/server";
import type { ActionResult } from "@/lib/action-result";
import { idempotency, int, settle, text } from "@/lib/actions";
import { api } from "@/lib/api/client";

export async function approveRequest(form: FormData): Promise<ActionResult> {
  const t = await getTranslations("agentActions");
  const result = await (
    await api()
  ).POST("/v1/agent-actions/{action_id}/approve", {
    params: { path: { action_id: text(form, "action_id") ?? "" } },
    headers: idempotency(form),
    body: { expected_approvals: int(form, "expected_approvals") },
  });
  if (result.response.status === 409) {
    refresh();
    return { ok: false, error: { status: 409, title: t("reviewChanged") } };
  }
  if (result.data?.status === "pending") return settle(result, t("recorded"));
  // Approved, but Fori could not do it (the slot filled meanwhile): say so, not "done".
  return settle(result, t(result.data?.status === "failed" ? "notDone" : "done"));
}

export async function rejectRequest(form: FormData): Promise<ActionResult> {
  const t = await getTranslations("agentActions");
  const result = await (
    await api()
  ).POST("/v1/agent-actions/{action_id}/reject", {
    params: { path: { action_id: text(form, "action_id") ?? "" } },
    headers: idempotency(form),
    body: {},
  });
  return settle(result, t("rejected"));
}
