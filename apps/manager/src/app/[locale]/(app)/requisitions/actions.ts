"use server";

import { getTranslations } from "next-intl/server";
import type { ActionResult } from "@/lib/action-result";
import { flag, idempotency, int, list, rials, settle, text } from "@/lib/actions";
import { api } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";

type Employment = "full_time" | "part_time" | "seasonal" | "temporary";
type Period = "hourly" | "daily" | "monthly";
type Doc =
  | "national_id_card"
  | "health_card"
  | "no_criminal_record"
  | "education_certificate"
  | "insurance_record"
  | "work_permit";

const ALL_DAYS = [0, 1, 2, 3, 4, 5, 6];

export async function createRequisition(form: FormData): Promise<ActionResult<{ id: string }>> {
  const t = await getTranslations("requisitions.toast");
  const shifts = [0, 1]
    .map((i) => ({
      name: text(form, `shift_${i}_name`),
      start: text(form, `shift_${i}_start`),
      end: text(form, `shift_${i}_end`),
    }))
    .filter((s): s is { name: string; start: string; end: string } => Boolean(s.name && s.start && s.end))
    .map((s) => ({ ...s, weekdays: ALL_DAYS }));
  const allocations = list(form, "branch_ids")
    .map((branch_id) => ({ branch_id, headcount: int(form, `headcount_${branch_id}`) ?? 1 }))
    .filter((a) => a.headcount > 0);
  const coverage = int(form, "min_shifts");
  const min = rials(form, "pay_min");
  const max = rials(form, "pay_max");
  const invalidMax = max === undefined && text(form, "pay_max") !== undefined;
  if (min === undefined || invalidMax) {
    const formText = await getTranslations("requisitions.form");
    const fields: Record<string, string> = {};
    if (min === undefined) fields.pay_min = formText("payNumber");
    if (invalidMax) fields.pay_max = formText("payNumber");
    return { ok: false, error: { status: 422, title: formText("checkPay"), fields } };
  }
  const result = await (
    await api()
  ).POST("/v1/requisitions", {
    headers: idempotency(form),
    body: {
      title: text(form, "title") ?? null,
      description: text(form, "description") ?? "",
      employment_type: (text(form, "employment_type") ?? "part_time") as Employment,
      pay: {
        min,
        max: max ?? null,
        period: (text(form, "pay_period") ?? "monthly") as Period,
        insurance: flag(form, "insurance"),
        basis: text(form, "pay_basis") ?? null,
      },
      shifts,
      required_documents: list(form, "documents") as Doc[],
      allocations,
      rules: coverage ? [{ type: "shift_coverage", params: { min_per_week: coverage } }] : [],
      channels: list(form, "channels"),
    },
  });
  const settled = await settle(result, t("created"));
  return settled.ok ? { ok: true, data: { id: result.data?.id ?? "" }, message: settled.message } : settled;
}

export async function changeState(form: FormData): Promise<ActionResult> {
  const t = await getTranslations("requisitions.toast");
  const id = text(form, "requisition_id") ?? "";
  const step = text(form, "step") as "open" | "pause" | "resume" | "close" | "duplicate";
  const client = await api();
  const path = { params: { path: { requisition_id: id } }, headers: idempotency(form) };
  const result =
    step === "open"
      ? await client.POST("/v1/requisitions/{requisition_id}/open", path)
      : step === "pause"
        ? await client.POST("/v1/requisitions/{requisition_id}/pause", path)
        : step === "resume"
          ? await client.POST("/v1/requisitions/{requisition_id}/resume", path)
          : step === "close"
            ? await client.POST("/v1/requisitions/{requisition_id}/close", path)
            : await client.POST("/v1/requisitions/{requisition_id}/duplicate", path);
  return settle(result, t(step));
}

export async function readBoardApplicants(form: FormData): Promise<ActionResult> {
  const t = await getTranslations("requisitions.toast");
  const id = text(form, "publication_id") ?? "";
  const result = await (
    await api()
  ).POST("/v1/publications/{publication_id}/sync", {
    params: { path: { publication_id: id } },
  });
  return settle(result, t("syncQueued"));
}

export async function previewAd(form: FormData): Promise<ActionResult<components["schemas"]["AdPreviewOut"]>> {
  const requisition = text(form, "requisition_id") ?? "";
  const branch = text(form, "branch_id") ?? "";
  if (!/^[a-zA-Z0-9_-]{1,100}$/.test(requisition) || !/^[a-zA-Z0-9_-]{1,100}$/.test(branch)) {
    const t = await getTranslations("errors");
    return { ok: false, error: { status: 422, title: t("genericTitle") } };
  }
  const result = await (
    await api()
  ).POST("/v1/requisitions/{requisition_id}/ad-preview", {
    headers: idempotency(form),
    params: { path: { requisition_id: requisition } },
    body: {
      polish: flag(form, "polish"),
      branch_ids: [branch],
      channels: ["resana"],
    },
  });
  return result.data ? { ok: true, data: result.data } : settle(result);
}
