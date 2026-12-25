import { execFileSync } from "node:child_process";
import { randomUUID } from "node:crypto";
import { fileURLToPath } from "node:url";
import AxeBuilder from "@axe-core/playwright";
import { type APIRequestContext, expect, type Page } from "@playwright/test";

const API = process.env.API_URL ?? "http://localhost:8000";
const CORE = process.env.CORE_URL ?? "http://localhost:8080";
const MAILPIT = process.env.MAILPIT_URL ?? "http://localhost:8025";
const REPO = fileURLToPath(new URL("../../..", import.meta.url));

export async function expectAccessible(page: Page) {
  // the title is streamed with the page's metadata and can land after the content
  await expect(page).toHaveTitle(/\S/);
  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag22aa"]).analyze();
  expect(results.violations).toEqual([]);
}

let staff: { token: string; org: string } | undefined;

/**
 * The seeded owner's Resana Core token and organisation: `TOKEN` and `ORG` from
 * `eval "$(make token)"`, else the seed script signs the owner in to Core (its pages and the
 * authorization-code flow) and prints them.
 */
function owner(): { token: string; org: string } {
  if (process.env.TOKEN && process.env.ORG) return { token: process.env.TOKEN, org: process.env.ORG };
  if (!staff) {
    const printed = execFileSync(
      "uv",
      ["run", "python", "scripts/seed_demo.py", "--env", "owner", "--core", CORE, "--api", API, "--mailpit", MAILPIT],
      { cwd: REPO, encoding: "utf8" },
    );
    const value = (name: string) => printed.match(new RegExp(`^${name}=(.+)$`, "m"))?.[1] ?? "";
    staff = { token: value("TOKEN"), org: value("ORG") };
  }
  return staff;
}

/**
 * The slug of a seeded, open ad (`make seed-demo`), asked of the API as the seeded owner. Slugs are
 * random per seed, so tests never hard-code one.
 */
export async function openAd(request: APIRequestContext, title = "صندوقدار"): Promise<string> {
  const { token, org } = owner();
  const headers = { Authorization: `Bearer ${token}`, "X-Resana-Org": org };
  const list = await (await request.get(`${API}/v1/requisitions?status=open`, { headers })).json();
  const requisition = list.items.find((r: { title: string }) => r.title === title) ?? list.items[0];
  const detail = await (await request.get(`${API}/v1/requisitions/${requisition.id}`, { headers })).json();
  return detail.openings[0].slug as string;
}

/** A fictional, valid Iranian mobile number nobody owns, different on every run. */
export function fictionalPhone(): string {
  return `0912${String(Math.floor(Math.random() * 1e7)).padStart(7, "0")}`;
}

/**
 * The first text Resana Core sent to `phone` that matches `pattern` (its first group, else the
 * match). In the compose stack Core's SMS provider is its e-mail-to-SMS gateway: each SMS is a
 * mail to 98…@sms.localhost, read here through Mailpit's API.
 */
export async function texted(request: APIRequestContext, phone: string, pattern: RegExp): Promise<string> {
  const box = `98${phone.slice(1)}@sms.localhost`;
  for (let tries = 0; tries < 60; tries++) {
    const found = await (await request.get(`${MAILPIT}/api/v1/search`, { params: { query: `to:"${box}"` } })).json();
    for (const message of found.messages ?? []) {
      const text = await (await request.get(`${MAILPIT}/api/v1/message/${message.ID}`)).json();
      const match = `${text.Text ?? ""}\n${text.HTML ?? ""}`.match(pattern);
      if (match) return match[1] ?? match[0];
    }
    await new Promise((resolve) => setTimeout(resolve, 500));
  }
  throw new Error(`nothing matching ${pattern} reached ${box}`);
}

const textedCode = (request: APIRequestContext, phone: string) => texted(request, phone, /\b(\d{6})\b/);

/** How many texts Core has sent to `phone` so far. */
export async function textCount(request: APIRequestContext, phone: string): Promise<number> {
  const box = `98${phone.slice(1)}@sms.localhost`;
  const found = await (await request.get(`${MAILPIT}/api/v1/search`, { params: { query: `to:"${box}"` } })).json();
  return Number(found.messages_count ?? found.messages?.length ?? 0);
}

/** Fori's API as the seeded owner (the branch's side of a scene the applicant then plays). */
export async function asOwner<T = Record<string, unknown>>(
  request: APIRequestContext,
  method: "GET" | "POST",
  path: string,
  data?: unknown,
): Promise<T> {
  const { token, org } = owner();
  const headers = { Authorization: `Bearer ${token}`, "X-Resana-Org": org, "Idempotency-Key": randomUUID() };
  const response = await request.fetch(`${API}${path}`, { method, headers, data });
  expect(response.ok(), `${method} ${path}: ${await response.text()}`).toBeTruthy();
  return (await response.json()) as T;
}

export interface Applicant {
  phone: string;
  applicationId: string;
  token: string;
  slotId?: string;
  bookingId?: string;
  checkinCode?: string;
}

/**
 * Someone applies to a seeded ad on Fori's public API, as the apply site does: the code Core
 * texts them, the application, and (`book`) the first free interview.
 */
export async function applicant(request: APIRequestContext, { book = false, coverage = 5 } = {}): Promise<Applicant> {
  const slug = await openAd(request);
  const ad = await (await request.get(`${API}/v1/public/openings/${slug}`)).json();
  const phone = fictionalPhone();
  const post = async (path: string, data: unknown) => {
    const response = await request.post(`${API}${path}`, { data, headers: { "Idempotency-Key": randomUUID() } });
    expect(response.ok(), `POST ${path}: ${await response.text()}`).toBeTruthy();
    return response.json();
  };
  const otp = await post("/v1/public/otp", { phone });
  const proof = await post("/v1/public/otp/verify", { otp_id: otp.otp_id, code: await textedCode(request, phone) });
  const applied = await post("/v1/public/applications", {
    requisition_id: ad.requisition_id,
    otp_verification: proof.otp_verification,
    name: "نسیم آزمون",
    branch_prefs: [ad.branch.id],
    shift_availability: ["morning", "evening"],
    answers: [
      { question_id: "legal_age_band", value: "adult" },
      { question_id: "shift_coverage", value: coverage },
      { question_id: "experience_same_role", value: "under_1y" },
    ],
    consent: { notice_version: ad.notice_version, pool_opt_in: false },
  });
  const person: Applicant = { phone, applicationId: applied.application_id, token: applied.candidate_token };
  if (book) {
    const slot = applied.slots[0];
    if (!slot) throw new Error("the seeded branch has no free interview slot");
    const path = `/v1/public/applications/${applied.candidate_token}/bookings`;
    const held = await post(path, { slot_id: slot.slot_id });
    const booked = await post(path, { hold_token: held.hold_token });
    Object.assign(person, { slotId: slot.slot_id, bookingId: booked.booking_id, checkinCode: booked.checkin_code });
  }
  return person;
}

/**
 * Phone → the code Core texted → the application form. `used` is the last code the number already
 * received, if any: the new one is awaited until it differs (texts come newest first).
 */
export async function verifyPhone(page: Page, phone = fictionalPhone(), used = "", onCode?: () => Promise<number>) {
  await page.locator("input[name=phone]").fill(phone);
  await page.locator("form button[type=submit]").first().click();
  let code = await textedCode(page.request, phone);
  for (let tries = 0; code === used && tries < 40; tries++) {
    await page.waitForTimeout(500);
    code = await textedCode(page.request, phone);
  }
  if (onCode) {
    await expect(page.locator("input[name=code]")).toBeVisible();
    await onCode();
  }
  await page.locator("input[name=code]").fill(code);
  await page.locator("form button[type=submit]").first().click();
  await expect(page.locator("input[name=name]")).toBeVisible();
}
