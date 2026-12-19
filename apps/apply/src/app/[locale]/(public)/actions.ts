"use server";

import { cookies } from "next/headers";
import { go as navigate } from "@/mobile/dispatch";
import { getLocale } from "next-intl/server";
import { api, isProblem, problemCode } from "@/lib/api/client";
import {
  applicationPath,
  applicationTarget,
  DRAFT_COOKIE,
  draftSession,
  isSession,
  pendingCode,
  proofFor,
} from "@/lib/apply-session";
import { DEVICE_COOKIE, OTP_COOKIE, PROOF_COOKIE } from "@/lib/constants";
import { booked, bookingAttempt } from "@/lib/booking";
import type { BookingView } from "@/lib/types";
import { flag, int, list, text } from "@/lib/form";
import { localePath } from "@/lib/paths";

const SECURE = process.env.NODE_ENV === "production";
const COOKIE = {
  httpOnly: true,
  sameSite: "lax",
  secure: SECURE,
  path: "/",
} as const;
const PURPOSES = ["apply", "portal", "device", "report"] as const;
const UPLOAD_TYPES = ["image/jpeg", "image/png", "image/heic", "application/pdf"] as const;

async function go(path: string, params: Record<string, string | undefined> = {}): Promise<never> {
  navigate(localePath(await getLocale(), path, params));
}

function idem(form: FormData): { "Idempotency-Key": string } {
  return { "Idempotency-Key": text(form, "_idem") ?? crypto.randomUUID() };
}

/** Where a portal form goes back to, with the outcome of the call. */
async function settle(token: string, ok: boolean, notice: string, error: unknown): Promise<never> {
  return go(`/me/${token}`, ok ? { notice } : { error: problemCode(error) });
}

// --- phone verification (apply, lost link, device) --------------------------------------------

export async function sendCode(form: FormData): Promise<void> {
  const back = text(form, "back") ?? "/";
  const wanted = text(form, "purpose");
  const purpose = PURPOSES.find((p) => p === wanted) ?? "apply";
  const target = purpose === "apply" ? applicationTarget(back) : undefined;
  if (purpose === "apply" && !target) return go("/");
  const client = await api();
  if (target?.id) {
    const link = await client.GET("/v1/public/apply-sessions/{session_id}", {
      params: { path: { session_id: target.id } },
      cache: "no-store",
    });
    const opening = await client.GET("/v1/public/openings/{slug}", {
      params: { path: { slug: target.slug } },
    });
    if (
      !link.data ||
      !opening.data ||
      link.data.opening_id !== opening.data.opening_id ||
      link.data.requisition_id !== opening.data.requisition_id
    )
      return go(back, { error: "resume_unavailable" });
  }
  const { data, error } = await client.POST("/v1/public/otp", {
    body: { phone: text(form, "phone") ?? "", purpose },
  });
  if (!data) return go(back, { step: "phone", error: problemCode(error) });
  (await cookies()).set(
    OTP_COOKIE,
    JSON.stringify({
      id: data.otp_id,
      to: data.destination_masked,
      purpose,
      ...(target ? { back, continueSms: flag(form, "continue_sms") } : {}),
    }),
    {
      ...COOKIE,
      maxAge: 600,
    },
  );
  return go(back, { step: "code" });
}

export async function verifyCode(form: FormData): Promise<void> {
  const back = text(form, "back") ?? "/";
  const jar = await cookies();
  const pending = pendingCode(jar.get(OTP_COOKIE)?.value);
  const purpose = text(form, "purpose");
  const target = purpose === "apply" ? applicationTarget(back) : undefined;
  if (!pending.id || pending.purpose !== purpose || (purpose === "apply" && (!target || pending.back !== back)))
    return go(back, { step: "phone", error: "otp_invalid" });
  const client = await api();
  const { data, error } = await client.POST("/v1/public/otp/verify", {
    body: { otp_id: pending.id ?? "", code: text(form, "code") ?? "" },
  });
  if (!data) return go(back, { step: "code", error: problemCode(error) });
  jar.delete(OTP_COOKIE);
  const device = text(form, "device_token");
  if (device && purpose === "device") {
    const proof = await client.POST("/v1/public/device-verifications", {
      params: { query: { token: device } },
      headers: idem(form),
      body: { otp_verification: data.otp_verification },
    });
    if (!proof.data) return go(back, { step: "phone", error: problemCode(proof.error) });
    jar.set(DEVICE_COOKIE, proof.data.device_token, {
      ...COOKIE,
      maxAge: 30 * 86400,
    });
    return go(back, { notice: "verified" });
  }
  if (text(form, "purpose") === "portal") {
    const sent = await client.POST("/v1/public/me/link", {
      headers: idem(form),
      body: { otp_verification: data.otp_verification },
    });
    return go(back, sent.response.ok ? { notice: "link_sent" } : { step: "phone", error: problemCode(sent.error) });
  }
  if (!target) return go(back, { step: "phone", error: "otp_invalid" });
  let id = target.id;
  if (!id) {
    const started = await client.POST("/v1/public/apply-sessions", {
      body: {
        slug: target.slug,
        tracking_code: target.tracking,
        channel: "web",
      },
    });
    id = started.data?.id;
    if (!isSession(id)) return go(back, { step: "phone", error: problemCode(started.error) });
  }
  const verified = await client.PATCH("/v1/public/apply-sessions/{session_id}", {
    params: { path: { session_id: id } },
    body: {
      otp_verification: data.otp_verification,
      request_continue_sms: pending.continueSms === true,
    },
  });
  if (!verified.data?.phone_verified || verified.data.id !== id) {
    return go(back, {
      step: "phone",
      error: verified.response.status === 404 ? "resume_unavailable" : problemCode(verified.error),
    });
  }
  jar.set(PROOF_COOKIE, JSON.stringify({ id, proof: data.otp_verification }), {
    ...COOKIE,
    maxAge: 1800,
  });
  jar.set(DRAFT_COOKIE, JSON.stringify({ id, landing: target.landing }), {
    ...COOKIE,
    maxAge: 7 * 86400,
  });
  return go(applicationPath(target.slug, target.tracking, target.source, id), {
    step: "form",
  });
}

// --- the application ----------------------------------------------------------------------------

/** The question answers of the apply form (also sent by "fix my answer"). */
function answersOf(form: FormData): { question_id: string; value: string | number }[] {
  const answers: { question_id: string; value: string | number }[] = [];
  const age = text(form, "legal_age_band");
  if (age) answers.push({ question_id: "legal_age_band", value: age });
  const coverage = int(form, "shift_coverage");
  if (coverage !== undefined) answers.push({ question_id: "shift_coverage", value: coverage });
  const experience = text(form, "experience");
  if (experience) answers.push({ question_id: "experience_same_role", value: experience });
  const start = text(form, "earliest_start_native") ?? text(form, "earliest_start");
  if (start) answers.push({ question_id: "earliest_start", value: start });
  for (const question_id of new Set(form.keys())) {
    const value = text(form, question_id);
    const document = /^document:[a-z_]+$/.test(question_id);
    const custom = /^custom:[12]$/.test(question_id);
    if (
      value &&
      ((document && ["have", "getting", "no"].includes(value)) || (custom && ["yes", "no"].includes(value)))
    ) {
      answers.push({ question_id, value });
    }
  }
  return answers;
}

export async function submitApplication(form: FormData): Promise<void> {
  const back = text(form, "back") ?? "/";
  const jar = await cookies();
  const target = applicationTarget(back);
  const id = target?.id;
  const proof = proofFor(jar.get(PROOF_COOKIE)?.value, id);
  if (!target || !id || !proof) return go(back, { step: "phone", error: "otp_invalid" });
  const client = await api();
  const clearSession = () => {
    jar.delete(PROOF_COOKIE);
    if (draftSession(jar.get(DRAFT_COOKIE)?.value, target.landing) === id) jar.delete(DRAFT_COOKIE);
  };
  const stopped = () => {
    clearSession();
    return go(target.landing, { error: "application_stopped" });
  };
  // The same rule applies to Save and Send. Only disclose the age band to the
  // authenticated cleanup path, and never fall through to a normal autosave.
  if (text(form, "legal_age_band") === "under_15") {
    const removal = await client
      .PATCH("/v1/public/apply-sessions/{session_id}", {
        params: { path: { session_id: id } },
        body: {
          otp_verification: proof,
          request_continue_sms: false,
          answers_partial: { answers: { legal_age_band: "under_15" } },
        },
      })
      .catch(() => undefined);
    if (removal?.response.status === 422 && problemCode(removal.error) === "under_legal_age") return stopped();
    if (problemCode(removal?.error) === "otp_invalid") {
      jar.delete(PROOF_COOKIE);
      return go(back, { step: "phone", error: "otp_invalid" });
    }
    return go(back, { step: "form", error: "removal_failed" });
  }
  if (text(form, "_intent") === "remove") return go(back, { step: "form", error: "choose_branch_age" });
  const name = text(form, "name") ?? "";
  const branch_prefs = list(form, "branch_prefs");
  const shifts = list(form, "shifts");
  const answers = answersOf(form);
  const save = () =>
    client.PATCH("/v1/public/apply-sessions/{session_id}", {
      params: { path: { session_id: id } },
      body: {
        otp_verification: proof,
        step: "answers",
        request_continue_sms: false,
        answers_partial: {
          name,
          branch_prefs,
          shifts,
          answers: Object.fromEntries(answers.map(({ question_id, value }) => [question_id, value])),
        },
      },
    });
  const draft = text(form, "_intent") === "save";
  if (draft || !branch_prefs.length || !text(form, "legal_age_band")) {
    const saved = await save();
    if (!saved.data) return go(back, { step: "form", error: problemCode(saved.error) });
    return go(back, draft ? { step: "form", notice: "draft_saved" } : { step: "form", error: "choose_branch_age" });
  }
  const { data, error, response } = await client.POST("/v1/public/applications", {
    headers: idem(form),
    body: {
      requisition_id: text(form, "requisition_id") ?? "",
      otp_verification: proof,
      apply_session_id: id,
      name,
      branch_prefs,
      shift_availability: shifts,
      answers,
      consent: {
        notice_version: text(form, "notice_version") ?? "",
        pool_opt_in: flag(form, "pool"),
      },
      source: target.tracking
        ? { tracking_code: target.tracking }
        : target.source === "phone_call"
          ? { channel: "phone_call" }
          : null,
    },
  });
  if (!data) {
    const code = problemCode(error);
    if (code === "under_legal_age" && response.status === 422) return stopped();
    if (code === "already_applied" && isProblem(error) && typeof error.candidate_token === "string") {
      clearSession();
      return go(`/me/${error.candidate_token}`, { notice: "already_applied" });
    }
    if (code === "otp_invalid") jar.delete(PROOF_COOKIE);
    else if (isProblem(error) && error.status === 422) await save();
    return go(back, {
      step: code === "otp_invalid" ? "phone" : "form",
      error: code,
    });
  }
  clearSession();
  return go(`/me/${data.candidate_token}`, { notice: "applied" });
}

export async function reportAd(form: FormData): Promise<void> {
  const slug = text(form, "slug") ?? "";
  const reason = text(form, "reason");
  const { error, response } = await (
    await api()
  ).POST("/v1/public/reports", {
    headers: idem(form),
    body: {
      slug,
      reason: reason === "asks_money" || reason === "fake_brand" || reason === "discrimination" ? reason : "other",
      details: text(form, "details") ?? "",
    },
  });
  if (!response.ok) return go(`/j/${slug}/report`, { error: problemCode(error) });
  return go(`/j/${slug}`, { notice: "reported" });
}

// --- the portal: bookings, waitlist, review, withdrawal -----------------------------------------

export async function book(form: FormData): Promise<void> {
  const token = text(form, "token") ?? "";
  const slot = text(form, "slot_id");
  const attempt = bookingAttempt(text(form, "_idem"));
  if (!/^[A-Za-z0-9_-]+$/.test(token)) return go("/");
  if (!slot || !attempt) return go(`/me/${token}`, { error: "invalid_booking_request" });
  const client = await api();
  const jar = await cookies();
  const path = "/v1/public/applications/{token}/bookings";
  // Only a retry key and slot ID are saved. The hold credential never leaves the server.
  const remember = () =>
    jar.set("fori_booking_attempt", JSON.stringify([slot, attempt]), {
      ...COOKIE,
      maxAge: 600,
    });
  const held = await client
    .POST(path, {
      params: { path: { token } },
      headers: { "Idempotency-Key": attempt },
      body: { slot_id: slot },
    })
    .catch(() => null);
  const hold = held?.data as { hold_token?: string } | undefined;
  if (!hold?.hold_token) {
    if (held && held.response.status < 500 && !held.response.ok) return settle(token, false, "", held.error);
    remember();
    return go(`/me/${token}`, { error: "booking_unknown" });
  }
  // The second leg must be as replayable as the first, including a lost acknowledgement.
  const result = await client
    .POST(path, {
      params: { path: { token } },
      headers: { "Idempotency-Key": `${attempt}:confirm` },
      body: { hold_token: hold.hold_token },
    })
    .catch(() => null);
  const receipt = result?.data as unknown as BookingView | undefined;
  if (result?.response.ok && booked(receipt) && receipt?.slot?.slot_id === slot) {
    jar.delete("fori_booking_attempt");
    return settle(token, true, "booked", null);
  }
  remember();
  if (result && !result.response.ok && result.response.status < 500) return settle(token, false, "", result.error);
  return go(`/me/${token}`, { error: "booking_unknown" });
}

export async function cancelBooking(form: FormData): Promise<void> {
  const token = text(form, "token") ?? "";
  const { error, response } = await (
    await api()
  ).POST("/v1/public/bookings/{token}/cancel", {
    params: { path: { token } },
    headers: idem(form),
  });
  return settle(token, response.ok, "cancelled", error);
}

export async function answerMove(form: FormData): Promise<void> {
  const token = text(form, "token") ?? "";
  const { error, response } = await (
    await api()
  ).POST("/v1/public/bookings/{token}/move", {
    params: { path: { token } },
    headers: idem(form),
    body: { accept: text(form, "answer") === "accept" },
  });
  return settle(token, response.ok, "move_answered", error);
}

export async function joinWaitlist(form: FormData): Promise<void> {
  const token = text(form, "token") ?? "";
  const { error, response } = await (
    await api()
  ).POST("/v1/public/applications/{token}/waitlist", {
    params: { path: { token } },
    headers: idem(form),
    body: { branch_id: text(form, "branch_id") ?? "", kind: "group_interview" },
  });
  return settle(token, response.ok, "waitlisted", error);
}

/** "Fix my answer": once per application, then the ad's rules run again. */
export async function fixAnswers(form: FormData): Promise<void> {
  const token = text(form, "token") ?? "";
  const { error, response } = await (
    await api()
  ).PATCH("/v1/public/applications/{token}", {
    params: { path: { token } },
    headers: idem(form),
    body: {
      branch_prefs: list(form, "branch_prefs"),
      shift_availability: list(form, "shifts"),
      answers: answersOf(form),
    },
  });
  if (!response.ok) return go(`/me/${token}/fix`, { error: problemCode(error) });
  return go(`/me/${token}`, { notice: "answers_fixed" });
}

export async function requestReview(form: FormData): Promise<void> {
  const token = text(form, "token") ?? "";
  const { error, response } = await (
    await api()
  ).POST("/v1/public/applications/{token}/human-review", {
    params: { path: { token } },
    headers: idem(form),
    body: { reason: text(form, "reason") ?? "" },
  });
  return settle(token, response.ok, "review_requested", error);
}

export async function answerTransfer(form: FormData): Promise<void> {
  const token = text(form, "token") ?? "";
  const { error, response } = await (
    await api()
  ).POST("/v1/public/applications/{token}/transfer", {
    params: { path: { token } },
    headers: idem(form),
    body: { accept: text(form, "answer") === "accept" },
  });
  return settle(token, response.ok, "transfer_answered", error);
}

export async function setPool(form: FormData): Promise<void> {
  const token = text(form, "token") ?? "";
  const on = text(form, "opt_in") === "true";
  const { error, response } = await (
    await api()
  ).PUT("/v1/public/applications/{token}/pool", {
    params: { path: { token } },
    headers: idem(form),
    body: { opt_in: on },
  });
  return settle(token, response.ok, on ? "pool_on" : "pool_off", error);
}

export async function withdraw(form: FormData): Promise<void> {
  const token = text(form, "token") ?? "";
  const { error, response } = await (
    await api()
  ).POST("/v1/public/applications/{token}/withdraw", {
    params: { path: { token } },
    headers: idem(form),
    body: { reason: text(form, "reason") ?? null },
  });
  return settle(token, response.ok, "withdrawn", error);
}

// --- answers from SMS links: the 24-hour check, a waitlist seat, a job offer, documents ---------

export async function confirmBooking(form: FormData): Promise<void> {
  const token = text(form, "token") ?? "";
  const answer = text(form, "answer") === "not_coming" ? "not_coming" : "coming";
  const { error, response } = await (
    await api()
  ).POST("/v1/public/bookings/{token}/confirm", {
    params: { path: { token } },
    headers: idem(form),
    body: { answer },
  });
  return go(`/c/${token}`, response.ok ? { done: answer } : { error: problemCode(error) });
}

export async function reschedule(form: FormData): Promise<void> {
  const token = text(form, "token") ?? "";
  const { error, response } = await (
    await api()
  ).POST("/v1/public/bookings/{token}/reschedule", {
    params: { path: { token } },
    headers: idem(form),
    body: { slot_id: text(form, "slot_id") ?? "" },
  });
  return go(`/c/${token}`, response.ok ? { done: "rescheduled" } : { step: "reschedule", error: problemCode(error) });
}

export async function answerWaitlist(form: FormData): Promise<void> {
  const token = text(form, "token") ?? "";
  const client = await api();
  const options = { params: { path: { token } }, headers: idem(form) };
  const accept = text(form, "answer") === "accept";
  const { error, response } = accept
    ? await client.POST("/v1/public/waitlist/{token}/accept", options)
    : await client.POST("/v1/public/waitlist/{token}/decline", options);
  return go(`/w/${token}`, response.ok ? { done: accept ? "accepted" : "declined" } : { error: problemCode(error) });
}

export async function answerOffer(form: FormData): Promise<void> {
  const token = text(form, "token") ?? "";
  const client = await api();
  const accept = text(form, "answer") === "accept";
  const { error, response } = accept
    ? await client.POST("/v1/public/offers/{token}/accept", {
        params: { path: { token } },
        headers: idem(form),
      })
    : await client.POST("/v1/public/offers/{token}/decline", {
        params: { path: { token } },
        headers: idem(form),
        body: { reason: text(form, "reason") ?? null },
      });
  return go(`/o/${token}`, response.ok ? { done: accept ? "accepted" : "declined" } : { error: problemCode(error) });
}

export async function answerReplacement(form: FormData): Promise<void> {
  const token = text(form, "token") ?? "";
  const { error, response } = await (
    await api()
  ).POST("/v1/public/replacements/{token}/answer", {
    params: { path: { token } },
    headers: idem(form),
    body: { yes: text(form, "answer") === "yes" },
  });
  return go(`/r/${token}`, response.ok ? {} : { error: problemCode(error) });
}

export async function uploadDocument(form: FormData): Promise<void> {
  const token = text(form, "token") ?? "";
  const file = form.get("file");
  const type = UPLOAD_TYPES.find((t) => file instanceof File && t === file.type);
  if (!(file instanceof File) || file.size === 0 || !type) return go(`/d/${token}`, { error: "file_type" });
  const { data, error } = await (
    await api()
  ).POST("/v1/public/document-requests/{token}/files", {
    params: { path: { token } },
    headers: idem(form),
    body: {
      item_id: text(form, "item_id") ?? "",
      filename: file.name,
      content_type: type,
      size: file.size,
    },
  });
  if (!data) return go(`/d/${token}`, { error: problemCode(error) });
  // the bytes go straight to Core files' signed URL, which scans them before anyone sees them
  const put = await fetch(data.upload_url, {
    method: "PUT",
    body: file,
    headers: { "Content-Type": type },
  }).catch(() => undefined);
  return go(`/d/${token}`, put?.ok ? { notice: "uploaded" } : { error: "upload_failed" });
}
