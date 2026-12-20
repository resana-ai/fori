"use server";

import { filterKeys } from "@/lib/application-filters";
import { getTranslations } from "next-intl/server";
import type { ActionResult } from "@/lib/action-result";
import { idempotency, settle, text } from "@/lib/actions";
import { api } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";
import { redirect } from "next/navigation";

type DecisionType = "offer" | "trial" | "hold" | "reject";
type Reason = "skills_in_interview" | "shift_mismatch" | "withdrew_in_session" | "trial_no_show" | "other";

export async function decide(form: FormData): Promise<ActionResult> {
  const t = await getTranslations("applications.toast");
  const type = (text(form, "type") ?? "hold") as DecisionType;
  const result = await (
    await api()
  ).POST("/v1/applications/{application_id}/decisions", {
    params: { path: { application_id: text(form, "application_id") ?? "" } },
    headers: idempotency(form),
    body: {
      type,
      reason_code: type === "reject" ? ((text(form, "reason_code") ?? "other") as Reason) : null,
      note: text(form, "note") ?? null,
    },
  });
  return settle(result, t(`decided.${type}`));
}

export async function undoDecision(form: FormData): Promise<ActionResult> {
  const t = await getTranslations("applications.toast");
  const result = await (
    await api()
  ).POST("/v1/decisions/{decision_id}/undo", {
    params: { path: { decision_id: text(form, "decision_id") ?? "" } },
    headers: idempotency(form),
  });
  return settle(result, t("undone"));
}

export async function addNote(form: FormData): Promise<ActionResult> {
  const t = await getTranslations("applications.toast");
  const result = await (
    await api()
  ).POST("/v1/applications/{application_id}/notes", {
    params: { path: { application_id: text(form, "application_id") ?? "" } },
    headers: idempotency(form),
    body: { body: text(form, "body") ?? "" },
  });
  return settle(result, t("noted"));
}

export async function inviteToBook(form: FormData): Promise<ActionResult> {
  const t = await getTranslations("applications.toast");
  const result = await (
    await api()
  ).POST("/v1/applications/{application_id}/invite-to-book", {
    params: { path: { application_id: text(form, "application_id") ?? "" } },
    headers: idempotency(form),
  });
  return settle(result, t("invited"));
}

export async function searchKadrJobs(
  id: string,
  query: string,
  cursor: string | null,
): Promise<ActionResult<components["schemas"]["KadrJobPage"]>> {
  const t = await getTranslations("applications");
  if (
    typeof id !== "string" ||
    !/^[a-zA-Z0-9_-]{1,40}$/.test(id) ||
    typeof query !== "string" ||
    query.length > 100 ||
    (cursor !== null && (typeof cursor !== "string" || !cursor.length || cursor.length > 512))
  ) {
    return { ok: false, error: { status: 400, title: t("kadrRestart") } };
  }
  const { data, response } = await (
    await api()
  ).GET("/v1/applications/{application_id}/kadr-job-search", {
    params: {
      path: { application_id: id },
      query: { q: query.trim() || undefined, limit: 20, cursor: cursor ?? undefined },
    },
  });
  if (response.status === 401) redirect("/api/auth/login");
  if (data && response.ok) return { ok: true, data };
  const invalid = response.status === 400 || response.status === 422;
  const unavailable = response.status === 403 || response.status === 404 || response.status === 409;
  return {
    ok: false,
    error: {
      status: response.status,
      title: t(invalid ? "kadrRestart" : unavailable ? "kadrUnavailable" : "kadrOffline"),
    },
  };
}

export async function transferToKadr(form: FormData): Promise<ActionResult> {
  const t = await getTranslations("applications");
  const application_id = text(form, "application_id") ?? "";
  const job_id = text(form, "job_id") ?? "";
  if (!/^[a-zA-Z0-9_-]{1,40}$/.test(application_id) || !/^[a-zA-Z0-9_-]{3,64}$/.test(job_id)) {
    return { ok: false, error: { status: 422, title: t("kadrUnavailable") } };
  }
  const result = await (
    await api()
  ).POST("/v1/applications/{application_id}/kadr-transfer", {
    params: { path: { application_id } },
    headers: idempotency(form),
    body: { job_id },
  });
  return settle(result, t("kadrSent"));
}

export async function saveView(form: FormData): Promise<ActionResult> {
  const t = await getTranslations("applications");
  const filters: Record<string, string> = {};
  for (const key of filterKeys) {
    const value = text(form, key);
    if (value) filters[key] = value;
  }
  const response = await (
    await api()
  ).POST("/v1/saved-views", {
    headers: idempotency(form),
    body: {
      name: text(form, "name") ?? "",
      resource: "applications",
      scope: "private",
      filters,
    },
  });
  return settle(response, t("viewSaved"));
}

export async function deleteView(form: FormData): Promise<ActionResult> {
  const t = await getTranslations("applications");
  const response = await (
    await api()
  ).DELETE("/v1/saved-views/{view_id}", {
    params: { path: { view_id: text(form, "view_id") ?? "" } },
  });
  return settle(response, t("viewDeleted"));
}

export async function dialApplicant(id: string) {
  const response = await (
    await api()
  ).POST("/v1/applications/{application_id}/call", {
    params: { path: { application_id: id } },
    headers: idempotency(),
  });
  const tel = response.data?.tel;
  if (!response.response.ok || typeof tel !== "string" || !/^tel:\+[0-9]{8,15}$/.test(tel)) return null;
  return { tel, until: Date.now() + 60_000 };
}
