import { afterEach, expect, it, vi } from "vitest";
import { sendCode, submitApplication, verifyCode } from "../app/[locale]/(public)/actions";
import { applicationPath, applicationTarget, DRAFT_COOKIE, draftSession, pendingCode, proofFor } from "./apply-session";
import { OTP_COOKIE, PROOF_COOKIE } from "./constants";

const values = new Map<string, string>();
const jar = {
  get: (key: string) => (values.has(key) ? { value: values.get(key) } : undefined),
  set: vi.fn((key: string, value: string) => {
    values.set(key, value);
  }),
  delete: (key: string) => values.delete(key),
};
vi.mock("next/headers", () => ({
  headers: async () => new Headers(),
  cookies: async () => jar,
}));
vi.mock("next/server", () => ({ connection: async () => undefined }));
vi.mock("next/navigation", () => ({
  redirect: (path: string) => {
    throw new Error(path);
  },
}));
vi.mock("next-intl/server", () => ({ getLocale: async () => "en" }));
afterEach(() => {
  vi.clearAllMocks();
  vi.unstubAllGlobals();
  values.clear();
});

const landing = "/j/central/apply?t=qr02";
const back = landing + "&session=aps_first";
const proof = "otv_only_server";
function form(params: Record<string, string> = {}) {
  const data = new FormData();
  for (const [key, value] of Object.entries({
    back,
    purpose: "apply",
    ...params,
  }))
    data.set(key, value);
  return data;
}

it("keeps tracking, phone calls and session identifiers distinct from verification", () => {
  expect(pendingCode("expired")).toEqual({});
  expect(draftSession("old", landing)).toBeUndefined();
  expect(applicationTarget("/j/%/apply")).toBeUndefined();
  expect(applicationTarget("/j/central/apply?session=other")).toBeUndefined();
  expect(applicationTarget("/j/central/apply?src=walk_in")).toBeUndefined();
  expect(applicationPath("central", "qr02", undefined, "aps_first")).toBe(back);
  expect(applicationPath("central", undefined, "phone_call")).toBe("/j/central/apply?src=phone_call");
  expect(applicationPath("central", proof, "other", proof)).toBe("/j/central/apply");
  expect(proofFor(proof, "aps_first")).toBeUndefined();
  expect(proofFor(JSON.stringify({ id: "aps_second", proof }), "aps_first")).toBeUndefined();
  expect(draftSession(JSON.stringify({ id: "aps_first", landing }), "/j/other/apply")).toBeUndefined();
  expect(draftSession(JSON.stringify({ id: "aps_first", landing }), landing)).toBe("aps_first");
});

it("will not send a code for a continuation link to a different opening", async () => {
  const send = vi.fn(async (request: Request) => {
    expect(request.method).toBe("GET");
    const opening_id = request.url.includes("/apply-sessions/") ? "branch_a" : "branch_b";
    return Response.json({ opening_id, requisition_id: "req_hiring" });
  });
  vi.stubGlobal("fetch", send);
  await expect(sendCode(form({ phone: "09120000121" }))).rejects.toThrow("resume_unavailable");
  expect(send).toHaveBeenCalledTimes(2);
  expect(values.size).toBe(0);
});

it.each(["portal", "device"])("keeps %s verification independent from saved application data", async (purpose) => {
  values.set(OTP_COOKIE, JSON.stringify({ id: "otp_local", purpose }));
  values.set(PROOF_COOKIE, JSON.stringify({ id: "aps_first", proof }));
  const send = vi.fn(async (request: Request) => {
    if (request.url.endsWith("/verify")) return Response.json({ otp_verification: "otv_other" });
    expect(request.url).toContain(purpose === "portal" ? "/me/link" : "/device-verifications");
    return Response.json({ device_token: "local_device" });
  });
  vi.stubGlobal("fetch", send);
  await expect(
    verifyCode(form({ purpose, back: "/", device_token: purpose === "device" ? "candidate_local" : "" })),
  ).rejects.toThrow(purpose === "portal" ? "notice=link_sent" : "notice=verified");
  expect(send).toHaveBeenCalledTimes(2);
  expect(proofFor(values.get(PROOF_COOKIE), "aps_first")).toBe(proof);
});

it("saves only defined declaration values, keeping the applicant's explicit answers", async () => {
  values.set(PROOF_COOKIE, JSON.stringify({ id: "aps_first", proof }));
  const send = vi.fn(async (request: Request) => {
    expect(request.method).toBe("PATCH");
    expect((await request.json()).answers_partial.answers).toEqual({
      "document:health_card": "getting",
      "custom:2": "no",
    });
    return Response.json({ id: "aps_first", phone_verified: true });
  });
  vi.stubGlobal("fetch", send);
  await expect(
    submitApplication(
      form({ _intent: "save", "document:health_card": "getting", "custom:1": "", "custom:2": "no", "custom:3": "yes" }),
    ),
  ).rejects.toThrow("notice=draft_saved");
  expect(send).toHaveBeenCalledTimes(1);
});

it("only creates a draft after verification and keeps the proof out of the redirect", async () => {
  const calls: string[] = [];
  vi.stubGlobal("fetch", async (request: Request) => {
    const path = new URL(request.url).pathname;
    calls.push(request.method + " " + path);
    expect(request.url).not.toContain(proof);
    const body = await request.json();
    if (path.endsWith("/otp")) return Response.json({ otp_id: "otp_local", destination_masked: "***" });
    if (path.endsWith("/verify")) return Response.json({ otp_verification: proof });
    if (path.endsWith("/apply-sessions")) {
      expect(body).toMatchObject({ slug: "central", tracking_code: "qr02" });
      return Response.json({ id: "aps_first" });
    }
    expect(body).toEqual({
      otp_verification: proof,
      request_continue_sms: false,
    });
    return Response.json({ id: "aps_first", phone_verified: true });
  });
  await expect(sendCode(form({ back: landing, phone: "09120000121" }))).rejects.toThrow(landing + "&step=code");
  expect(calls).toEqual(["POST /v1/public/otp"]);
  await expect(verifyCode(form({ back: landing, code: "00000" }))).rejects.toThrow(back + "&step=form");
  expect(calls).toEqual([
    "POST /v1/public/otp",
    "POST /v1/public/otp/verify",
    "POST /v1/public/apply-sessions",
    "PATCH /v1/public/apply-sessions/aps_first",
  ]);
  expect(jar.set).toHaveBeenCalledWith(
    PROOF_COOKIE,
    expect.any(String),
    expect.objectContaining({ httpOnly: true, maxAge: 1800 }),
  );
  expect(proofFor(values.get(PROOF_COOKIE), "aps_first")).toBe(proof);
});

it("asks for a continuation SMS only when requested on the phone form", async () => {
  values.set(
    OTP_COOKIE,
    JSON.stringify({
      id: "otp_local",
      purpose: "apply",
      back,
      continueSms: true,
    }),
  );
  const send = vi.fn(async (request: Request) => {
    if (request.url.endsWith("/verify")) return Response.json({ otp_verification: proof });
    expect(request.method).toBe("PATCH");
    expect(await request.json()).toEqual({
      otp_verification: proof,
      request_continue_sms: true,
    });
    return Response.json({ id: "aps_first", phone_verified: true });
  });
  vi.stubGlobal("fetch", send);
  await expect(verifyCode(form({ code: "00000" }))).rejects.toThrow(back + "&step=form");
  expect(send).toHaveBeenCalledTimes(2);
});

it("refuses to use another tab's pending challenge or proof", async () => {
  values.set(OTP_COOKIE, JSON.stringify({ id: "otp_local", purpose: "apply", back: landing }));
  values.set(PROOF_COOKIE, JSON.stringify({ id: "aps_second", proof }));
  const send = vi.fn();
  vi.stubGlobal("fetch", send);
  await expect(verifyCode(form())).rejects.toThrow("otp_invalid");
  await expect(submitApplication(form())).rejects.toThrow("otp_invalid");
  expect(send).not.toHaveBeenCalled();
});

it("saves a partial draft without inventing an adult age, recording consent or submitting", async () => {
  values.set(PROOF_COOKIE, JSON.stringify({ id: "aps_first", proof }));
  const send = vi.fn(async (request: Request) => {
    expect(request.method).toBe("PATCH");
    expect(await request.json()).toEqual({
      otp_verification: proof,
      step: "answers",
      request_continue_sms: false,
      answers_partial: {
        name: "Alex",
        branch_prefs: ["br_a"],
        shifts: ["night"],
        answers: { shift_coverage: 3 },
      },
    });
    return Response.json({ id: "aps_first", phone_verified: true });
  });
  vi.stubGlobal("fetch", send);
  await expect(
    submitApplication(
      form({
        _intent: "save",
        name: "Alex",
        pool: "on",
        branch_prefs: "br_a",
        shifts: "night",
        shift_coverage: "۳",
      }),
    ),
  ).rejects.toThrow("notice=draft_saved");
  expect(send).toHaveBeenCalledTimes(1);
  expect(values.has(PROOF_COOKIE)).toBe(true);
});

it("never treats a stale removal action as an application", async () => {
  values.set(PROOF_COOKIE, JSON.stringify({ id: "aps_first", proof }));
  const send = vi.fn();
  vi.stubGlobal("fetch", send);
  await expect(
    submitApplication(form({ _intent: "remove", legal_age_band: "adult", branch_prefs: "br_a" })),
  ).rejects.toThrow("choose_branch_age");
  expect(send).not.toHaveBeenCalled();
});

it.each(["save", "submit", "remove"])(
  "stops an ineligible %s before forwarding any personal answers",
  async (_intent) => {
    values.set(PROOF_COOKIE, JSON.stringify({ id: "aps_first", proof }));
    values.set(DRAFT_COOKIE, JSON.stringify({ id: "aps_first", landing }));
    const requests: Request[] = [];
    vi.stubGlobal("fetch", async (request: Request) => {
      requests.push(request);
      return Response.json({ type: "about:blank", status: 422, code: "under_legal_age" }, { status: 422 });
    });
    await expect(
      submitApplication(
        form({
          _intent,
          name: "Alex",
          legal_age_band: "under_15",
          pool: "on",
          branch_prefs: "br_a",
          shifts: "morning",
          "custom:1": "yes",
        }),
      ),
    ).rejects.toThrow(landing + "&error=application_stopped");
    expect(requests).toHaveLength(1);
    expect(requests[0]?.method).toBe("PATCH");
    expect(await requests[0]?.json()).toEqual({
      otp_verification: proof,
      request_continue_sms: false,
      answers_partial: { answers: { legal_age_band: "under_15" } },
    });
    expect(values.size).toBe(0);
  },
);

it.each(["offline", "busy"])("keeps the proof to retry if the discard cannot be confirmed (%s)", async (reason) => {
  values.set(PROOF_COOKIE, JSON.stringify({ id: "aps_first", proof }));
  values.set(DRAFT_COOKIE, JSON.stringify({ id: "aps_first", landing }));
  const send = vi.fn(async () => {
    if (reason === "offline") throw new TypeError("offline");
    return Response.json({ type: "about:blank", status: 503, code: "retry" }, { status: 503 });
  });
  vi.stubGlobal("fetch", send);
  await expect(submitApplication(form({ legal_age_band: "under_15" }))).rejects.toThrow("error=removal_failed");
  expect(values.size).toBe(2);
  expect(send).toHaveBeenCalledTimes(1);
});

it("never removes a different draft handle if the server stops submission", async () => {
  values.set(PROOF_COOKIE, JSON.stringify({ id: "aps_first", proof }));
  const second = JSON.stringify({ id: "aps_second", landing });
  values.set(DRAFT_COOKIE, second);
  const send = vi.fn(async () =>
    Response.json({ type: "about:blank", status: 422, code: "under_legal_age" }, { status: 422 }),
  );
  vi.stubGlobal("fetch", send);
  await expect(submitApplication(form({ legal_age_band: "adult", branch_prefs: "br_a" }))).rejects.toThrow(
    "application_stopped",
  );
  expect(values.has(PROOF_COOKIE)).toBe(false);
  expect(values.get(DRAFT_COOKIE)).toBe(second);
  expect(send).toHaveBeenCalledTimes(1);
});

it("submits the exact saved session, date, verified phone and attributed source only once", async () => {
  values.set(PROOF_COOKIE, JSON.stringify({ id: "aps_first", proof }));
  const send = vi.fn(async (request: Request) => {
    expect(request.method).toBe("POST");
    expect(await request.json()).toMatchObject({
      apply_session_id: "aps_first",
      otp_verification: proof,
      source: { tracking_code: "qr02" },
      answers: [
        { question_id: "legal_age_band", value: "adult" },
        { question_id: "earliest_start", value: "2027-02-14" },
      ],
    });
    return Response.json({ candidate_token: "portal_local" });
  });
  vi.stubGlobal("fetch", send);
  await expect(
    submitApplication(
      form({
        name: "Alex",
        branch_prefs: "br_a",
        legal_age_band: "adult",
        earliest_start_native: "2027-02-14",
      }),
    ),
  ).rejects.toThrow("/en/me/portal_local?notice=applied");
  expect(send).toHaveBeenCalledTimes(1);
  expect(values.has(PROOF_COOKIE)).toBe(false);
});
