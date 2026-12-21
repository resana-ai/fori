"use server";

import { getTranslations } from "next-intl/server";
import type { ActionResult } from "@/lib/action-result";
import { idempotency, int, list, settle, text } from "@/lib/actions";
import { api } from "@/lib/api/client";

export async function startReplacement(form: FormData): Promise<ActionResult> {
  const t = await getTranslations("replacements.toast");
  const [opening = "", shift = ""] = (text(form, "seat") ?? "").split("|");
  const result = await (
    await api()
  ).POST("/v1/replacements", {
    headers: idempotency(form),
    body: { opening_id: opening, shift_key: shift, start_date: text(form, "start_date") ?? "" },
  });
  return settle(result, t("started"));
}

export async function askPeople(form: FormData): Promise<ActionResult> {
  const t = await getTranslations("replacements.toast");
  const ids = list(form, "application_ids");
  const result = await (
    await api()
  ).POST("/v1/replacements/{replacement_id}/ask", {
    params: { path: { replacement_id: text(form, "replacement_id") ?? "" } },
    headers: idempotency(form),
    body: { application_ids: ids, expected_count: int(form, "expected_count") ?? ids.length },
  });
  return settle(result, t("asked", { count: ids.length }));
}

export async function changeReplacement(form: FormData): Promise<ActionResult> {
  const t = await getTranslations("replacements.toast");
  const step = text(form, "step");
  const client = await api();
  const options = {
    params: { path: { replacement_id: text(form, "replacement_id") ?? "" } },
    headers: idempotency(form),
  };
  if (step === "offer") {
    return settle(await client.POST("/v1/replacements/{replacement_id}/offer", options), t("offer"));
  }
  if (step === "reopen") {
    return settle(await client.POST("/v1/replacements/{replacement_id}/reopen", options), t("reopened"));
  }
  return settle(await client.POST("/v1/replacements/{replacement_id}/close", options), t("closed"));
}
