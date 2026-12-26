import { execFileSync } from "node:child_process";
import { randomUUID } from "node:crypto";
import { fileURLToPath } from "node:url";
import AxeBuilder from "@axe-core/playwright";
import { type APIRequestContext, type Cookie, expect, type Page } from "@playwright/test";

/** The demo people `make seed-demo` signs up in Resana Core (scripts/seed_demo.py). */
export type Person = "owner" | "hq" | "region" | "manager" | "lead";
const DOMAIN = process.env.SEED_DOMAIN ?? "fori.localhost";
const PASSWORD = process.env.SEED_PASSWORD ?? "Fori-Demo-Pass-2026";

// Each person's session at Resana Core, kept by this worker the way a browser keeps it: a test
// that signs in again goes through /oauth/authorize without typing the password (Core limits
// password sign-ins per address, and every test here comes from one).
const resanaSessions = new Map<Person, Cookie[]>();

/**
 * «Sign in with Resana» as a person would: the console sends the browser to Resana Core's
 * /oauth/authorize; Core shows its own sign-in page unless the person is still signed in there, and
 * the e-mail and password of a seeded person bring the browser back to the console with a session.
 */
export async function signIn(page: Page, who: Person, returnTo = "/dashboard") {
  const context = page.context();
  await context.addCookies(resanaSessions.get(who) ?? []);
  const back = (url: URL) =>
    url.port !== new URL(CORE).port && !url.pathname.startsWith("/api/auth") && !url.pathname.startsWith("/oauth");
  await page.goto(`/api/auth/login?returnTo=${encodeURIComponent(returnTo)}`);
  await page.waitForURL((url) => url.pathname === "/signin" || back(url));
  if (new URL(page.url()).pathname === "/signin") {
    const form = page.locator('form[action="/signin"]');
    await form.locator("input[name=email]").fill(`${who}@${DOMAIN}`);
    await form.locator("input[name=password]").fill(PASSWORD);
    await form.locator("button[type=submit]").click();
    await page.waitForURL(back);
  }
  resanaSessions.set(
    who,
    (await context.cookies(CORE)).filter((cookie) => cookie.name.startsWith("resana_")),
  );
}

export async function expectAccessible(page: Page) {
  // the title is streamed with the page's metadata and can land after the content
  await expect(page).toHaveTitle(/\S/);
  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag22aa"]).analyze();
  expect(results.violations).toEqual([]);
}

const API = process.env.API_URL ?? "http://localhost:8000";
const CORE = process.env.CORE_URL ?? "http://localhost:8080";
const MAILPIT = process.env.MAILPIT_URL ?? "http://localhost:8025";
const REPO = fileURLToPath(new URL("../../..", import.meta.url));

let staff: { token: string; org: string } | undefined;

/**
 * The seeded owner's Resana Core token and organisation: `TOKEN` and `ORG` from
 * `eval "$(make token)"`, else the seed script signs the owner in to Core (its pages and the
 * authorization-code flow) and prints them.
 */
export function owner(): { token: string; org: string } {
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

/** Fori's API as the seeded owner (setting the scene a test then plays in the browser). */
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

/** A fictional, valid Iranian mobile number nobody owns, different on every run. */
export function fictionalPhone(): string {
  return `0912${String(Math.floor(Math.random() * 1e7)).padStart(7, "0")}`;
}

/** A fictional Persian first name, different enough per run to find its row on a page. */
export function fictionalName(): string {
  const syllables = ["ما", "را", "نی", "سا", "دی", "لا", "مو", "تی", "کا", "هو", "بی", "زه", "نو", "پا"];
  const pick = () => syllables[Math.floor(Math.random() * syllables.length)];
  return `${pick()}${pick()}${pick()}`;
}

/**
 * The code Resana Core texted to `phone`: in the compose stack Core's SMS provider is its
 * e-mail-to-SMS gateway, so each SMS is a mail to 98…@sms.localhost, read through Mailpit's API.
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

export interface Applicant {
  name: string;
  phone: string;
  applicationId: string;
  token: string;
  slotId?: string;
  bookingId?: string;
  checkinCode?: string;
}

/**
 * Someone applies to an open, seeded ad the way the apply site does it, on Fori's public API:
 * the code Core texts them, the application, and (`book`) the first free interview.
 */
export async function applicant(request: APIRequestContext, { book = false } = {}): Promise<Applicant> {
  const list = await asOwner<{ items: { id: string; title: string }[] }>(
    request,
    "GET",
    "/v1/requisitions?status=open",
  );
  const requisition = list.items.find((r) => r.title === "صندوقدار") ?? list.items[0];
  if (!requisition) throw new Error("no open requisition: run make seed-demo");
  const detail = await asOwner<{ openings: { slug: string; branch_id: string }[] }>(
    request,
    "GET",
    `/v1/requisitions/${requisition.id}`,
  );
  const opening = detail.openings[0];
  if (!opening) throw new Error("the requisition has no opening");
  const ad = await (await request.get(`${API}/v1/public/openings/${opening.slug}`)).json();
  const phone = fictionalPhone();
  const name = `${fictionalName()} آزمون`;
  const post = async (path: string, data: unknown) => {
    const response = await request.post(`${API}${path}`, { data, headers: { "Idempotency-Key": randomUUID() } });
    expect(response.ok(), `POST ${path}: ${await response.text()}`).toBeTruthy();
    return response.json();
  };
  const otp = await post("/v1/public/otp", { phone });
  const proof = await post("/v1/public/otp/verify", {
    otp_id: otp.otp_id,
    code: await texted(request, phone, /\b(\d{6})\b/),
  });
  const applied = await post("/v1/public/applications", {
    requisition_id: requisition.id,
    otp_verification: proof.otp_verification,
    name,
    branch_prefs: [opening.branch_id],
    shift_availability: ["morning", "evening"],
    answers: [
      { question_id: "legal_age_band", value: "adult" },
      { question_id: "shift_coverage", value: 5 },
      { question_id: "experience_same_role", value: "under_1y" },
    ],
    consent: { notice_version: ad.notice_version, pool_opt_in: false },
  });
  const person: Applicant = { name, phone, applicationId: applied.application_id, token: applied.candidate_token };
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
