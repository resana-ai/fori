"use server";

import { getTranslations } from "next-intl/server";
import type { ActionResult } from "@/lib/action-result";
import { idempotency, int, list, settle, text } from "@/lib/actions";
import { refresh } from "next/cache";
import { latin } from "@/lib/form";
import { api, isProblem } from "@/lib/api/client";

export async function sendOffers(form: FormData): Promise<ActionResult<{ challenge?: string }>> {
  const t = await getTranslations("offers.toast");
  const ids = list(form, "offer_ids");
  const client = await api();
  const requestId = text(form, "action_id");
  const approval = {
    reviewed: Object.fromEntries(ids.map((id) => [id, text(form, `review:${id}`) ?? ""])),
    step_up_otp_id: text(form, "step_up_otp_id") ?? null,
    step_up_code: latin(text(form, "step_up_code") ?? "") || null,
  };
  const result = requestId
    ? await client.POST("/v1/agent-actions/{action_id}/approve", {
        params: { path: { action_id: requestId } },
        headers: idempotency(form),
        body: { ...approval, expected_approvals: int(form, "expected_approvals") },
      })
    : await client.POST("/v1/offers/send", {
        headers: idempotency(form),
        body: {
          ...approval,
          offer_ids: ids,
          expected_count: int(form, "expected_count") ?? ids.length,
          channels: ["sms", "bale", "telegram"],
        },
      });
  if (isProblem(result.error)) {
    const problem = result.error;
    if (problem.code === "step_up_required" && typeof problem.step_up_otp_id === "string") {
      return { ok: true, data: { challenge: problem.step_up_otp_id }, message: t("code") };
    }
    if (problem.code === "list_changed" || problem.code === "offer_contact_unavailable") {
      refresh();
      return { ok: false, error: { status: 409, title: t("changed") } };
    }
  }
  if (requestId && result.response.ok && result.data && "status" in result.data && result.data.status === "pending") {
    refresh();
    return { ok: true, message: (await getTranslations("agentActions"))("recorded") };
  }
  const delivery = (requestId ? result.data?.result : result.data) as Record<string, unknown> | null | undefined;
  const sent = delivery?.sent;
  if (result.response.ok && (!Array.isArray(sent) || sent.length !== ids.length)) {
    refresh();
    return { ok: false, error: { status: 409, title: t("changed") } };
  }
  const answer = await settle(result, t("sent", { count: Array.isArray(sent) ? sent.length : 0 }));
  return answer.ok ? { ok: true, message: answer.message } : answer;
}

export async function withdrawOffer(form: FormData): Promise<ActionResult> {
  const t = await getTranslations("offers.toast");
  const result = await (
    await api()
  ).POST("/v1/offers/{offer_id}/withdraw", {
    params: { path: { offer_id: text(form, "offer_id") ?? "" } },
    headers: idempotency(form),
  });
  return settle(result, t("withdrawn"));
}

export async function confirmStart(form: FormData): Promise<ActionResult> {
  const t = await getTranslations("offers.toast");
  const started = text(form, "started") === "yes";
  const client = await api();
  const path = { params: { path: { offer_id: text(form, "offer_id") ?? "" } }, headers: idempotency(form) };
  const result = started
    ? await client.POST("/v1/offers/{offer_id}/confirm-start", path)
    : await client.POST("/v1/offers/{offer_id}/no-start", path);
  return settle(result, t(started ? "started" : "noStart"));
}
