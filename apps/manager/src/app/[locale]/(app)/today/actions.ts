"use server";

import { getTranslations } from "next-intl/server";
import type { ActionResult } from "@/lib/action-result";
import { idempotency, settle, text } from "@/lib/actions";
import { api } from "@/lib/api/client";
import { latin } from "@/lib/form";

export async function checkInByCode(form: FormData): Promise<ActionResult> {
  const t = await getTranslations("today.toast");
  const result = await (
    await api()
  ).POST("/v1/slots/{slot_id}/check-in", {
    params: { path: { slot_id: text(form, "slot_id") ?? "" } },
    headers: idempotency(form),
    body: { code: latin(text(form, "code") ?? "") },
  });
  return settle(result, t("checkedIn"));
}

export async function checkInByQr(form: FormData): Promise<ActionResult> {
  const t = await getTranslations("today.toast");
  const result = await (
    await api()
  ).POST("/v1/slots/{slot_id}/check-in", {
    params: { path: { slot_id: text(form, "slot_id") ?? "" } },
    headers: idempotency(form),
    body: { qr_token: text(form, "qr_token") ?? "" },
  });
  return settle(result, t("checkedIn"));
}

export async function checkInByHand(form: FormData): Promise<ActionResult> {
  const t = await getTranslations("today.toast");
  const result = await (
    await api()
  ).POST("/v1/bookings/{booking_id}/check-in", {
    params: { path: { booking_id: text(form, "booking_id") ?? "" } },
    headers: idempotency(form),
    body: { method: "manual" },
  });
  return settle(result, t("checkedIn"));
}

export async function markNoShow(form: FormData): Promise<ActionResult> {
  const t = await getTranslations("today.toast");
  const result = await (
    await api()
  ).POST("/v1/bookings/{booking_id}/no-show", {
    params: { path: { booking_id: text(form, "booking_id") ?? "" } },
    headers: idempotency(form),
  });
  return settle(result, t("noShow"));
}

export async function undoCheckIn(form: FormData): Promise<ActionResult> {
  const t = await getTranslations("today.toast");
  const result = await (
    await api()
  ).POST("/v1/bookings/{booking_id}/undo-check-in", {
    params: { path: { booking_id: text(form, "booking_id") ?? "" } },
    headers: idempotency(form),
  });
  return settle(result, t("undone"));
}
