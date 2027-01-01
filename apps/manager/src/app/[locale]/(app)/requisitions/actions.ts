"use server";

import { getTranslations } from "next-intl/server";
import type { ActionResult } from "@/lib/action-result";
import { flag, idempotency, list, rials, settle, text } from "@/lib/actions";
import { api } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";
import { parseWholeNumber } from "@/lib/toman";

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
  const messages = await getTranslations("requisitions.form");
  const errors: Record<string, string> = {};
  const shifts = [];
  for (const index of [0, 1]) {
    const prefix = `shift_${index}_`;
    const name = text(form, prefix + "name");
    const start = text(form, prefix + "start");
    const end = text(form, prefix + "end");
    if (!name && !start && !end) continue;
    if (name && start && end) shifts.push({ name, start, end, weekdays: ALL_DAYS });
    else {
      if (!name) errors[prefix + "name"] = messages("incompleteShift");
      if (!start) errors[prefix + "start"] = messages("incompleteShift");
      if (!end) errors[prefix + "end"] = messages("incompleteShift");
    }
  }
  const minimum = text(form, "min_shifts");
  const coverage = parseWholeNumber(minimum ?? "");
  if (minimum && (coverage === undefined || coverage < 1 || coverage > 7)) {
    errors.min_shifts = messages("invalidMinimum");
  }
  const allocations = [];
  for (const branch_id of list(form, "branch_ids")) {
    const field = `headcount_${branch_id}`;
    const headcount = parseWholeNumber(text(form, field) ?? "");
    if (headcount === undefined || headcount < 1 || headcount > 500) errors[field] = messages("invalidHeadcount");
    else allocations.push({ branch_id, headcount });
  }
  if (Object.keys(errors).length) {
    return { ok: false, error: { status: 422, title: messages("checkSchedule"), fields: errors } };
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
