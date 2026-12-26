import { type APIRequestContext, expect, type Page, test } from "@playwright/test";
import fa from "../src/i18n/messages/fa.json" with { type: "json" };
import { applicant, asOwner, expectAccessible, fictionalPhone, openAd, texted, verifyPhone } from "./helpers";

/**
 * The applicant's side end to end on the compose stack: every server action posts to Fori's API,
 * codes and links arrive as texts from Resana Core (read in Mailpit), and the branch's side of a
 * scene is set on the API as the seeded owner. These write data, so they run once (desktop-fa only,
 * see playwright.config.ts).
 */

const status = (page: Page) => page.getByRole("status");
// the form's own alert (Next.js keeps an empty role=alert route announcer on every page)
const alert = (page: Page) => page.locator('[data-slot="alert"]');

test("a refused number and a wrong code each say why, and the form stays where it was", async ({ page, request }) => {
  await page.goto(`/j/${await openAd(request)}/apply`);
  await page.locator("input[name=phone]").fill("+447700900123"); // a mobile number, not Iranian
  await page.locator("form button[type=submit]").first().click();
  await expect(alert(page)).toContainText(fa.problems.not_iranian_mobile);
  await page.locator("input[name=phone]").fill(fictionalPhone());
  await page.locator("form button[type=submit]").first().click();
  await page.locator("input[name=code]").fill("000000");
  await page.locator("form button[type=submit]").first().click();
  await expect(page).toHaveURL(/step=code/);
  await expect(alert(page)).toContainText(fa.problems.otp_invalid);
  await expectAccessible(page);
});

test("a lost portal link comes again by text, and applying twice leads to the same portal", async ({
  page,
  request,
}) => {
  const person = await applicant(request);
  const used = await texted(request, person.phone, /\b(\d{6})\b/);
  await page.goto("/");
  await page.locator("input[name=phone]").fill(person.phone);
  await page.locator("form button[type=submit]").first().click();
  await page.locator("input[name=code]").fill(await newCode(page, request, person.phone, used));
  await page.locator("form button[type=submit]").first().click();
  await expect(status(page)).toContainText(fa.notices.link_sent);
  const link = await texted(request, person.phone, /(\/me\/[A-Za-z0-9_-]{16,})/);
  await page.goto(link);
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();

  await page.goto(`/j/${await openAd(request)}`);
  await page.getByRole("link", { name: "ثبت‌نام در دو دقیقه" }).click();
  await verifyPhone(page, person.phone, await texted(request, person.phone, /\b(\d{6})\b/));
  await page.locator("input[name=name]").fill("نسیم آزمون");
  await page.locator("input[name=shifts]").first().check();
  await page.locator("input[name=shift_coverage]").fill("۵");
  await page.locator("input[name=legal_age_band][value=adult]").check();
  await page.getByRole("button", { name: "ارسال درخواست" }).click();
  await expect(page).toHaveURL(/\/me\/[^/?]+\?notice=already_applied/);
  await expect(status(page)).toContainText(fa.notices.already_applied);
});

test("someone reports a suspicious ad", async ({ page, request }) => {
  await page.goto(`/j/${await openAd(request)}/report`);
  await page.locator("input[name=reason][value=asks_money]").check();
  await page.locator("textarea[name=details]").fill("برای مصاحبه پول خواستند");
  await page.getByRole("button", { name: fa.report.send }).click();
  await expect(status(page)).toContainText(fa.notices.reported);
});

test("the portal books, cancels, keeps me posted and withdraws", async ({ page, request }) => {
  const person = await applicant(request);
  await page.goto(`/me/${person.token}`);
  await page.getByRole("button", { name: fa.portal.slots.book }).first().click();
  await expect(page).toHaveURL(/notice=booked/);
  await expect(page.getByText(fa.portal.booking.interview)).toBeVisible();
  await page.getByRole("button", { name: fa.portal.booking.cancel }).click();
  await expect(page).toHaveURL(/notice=cancelled/);
  await page.getByRole("button", { name: fa.portal.pool.start }).click();
  await expect(status(page)).toContainText(fa.notices.pool_on);
  await page.getByText(fa.portal.withdraw.title).click();
  await page.getByRole("button", { name: fa.portal.withdraw.confirm }).click();
  await expect(status(page)).toContainText(fa.notices.withdrawn);
  await expectAccessible(page);
});

test("someone the rules turned away asks a person to look again", async ({ page, request }) => {
  const person = await applicant(request, { coverage: 1 }); // fewer shifts than the ad asks for
  await page.goto(`/me/${person.token}`);
  await page.getByText(fa.portal.review.ask).click();
  await page.locator("textarea[name=reason]").first().fill("شیفت عصر را هم می‌توانم");
  await page.getByRole("button", { name: fa.portal.review.send }).click();
  await expect(status(page)).toContainText(fa.notices.review_requested);
  await expectAccessible(page);
});

test("the interview text's link confirms the time or moves it", async ({ page, request }) => {
  const person = await applicant(request, { book: true });
  const link = await texted(request, person.phone, /(\/c\/[A-Za-z0-9_-]{16,})/);
  await page.goto(link);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(fa.confirm.title);
  await page.getByRole("link", { name: fa.confirm.another }).click();
  await page.getByRole("button", { name: fa.confirm.move }).first().click();
  await expect(page.getByText(fa.confirm.done.rescheduled)).toBeVisible();
  await page.goto(link);
  await page.getByRole("button", { name: fa.confirm.coming }).click();
  await expect(page.getByText(fa.confirm.done.coming)).toBeVisible();
});

test("an offer by text opens only on the applicant's phone, then is accepted", async ({ page, request }) => {
  const person = await applicant(request, { book: true });
  await asOwner(request, "POST", `/v1/slots/${person.slotId}/check-in`, { code: person.checkinCode });
  await asOwner(request, "POST", `/v1/applications/${person.applicationId}/decisions`, { type: "offer" });
  const drafts = await asOwner<{ id: string; application_id: string }[]>(request, "GET", "/v1/offers?status=draft");
  const draft = drafts.find((o) => o.application_id === person.applicationId);
  expect(draft).toBeTruthy();
  await asOwner(request, "POST", "/v1/offers/send", { offer_ids: [draft?.id], expected_count: 1, channels: ["sms"] });
  const link = await texted(request, person.phone, /(\/o\/[A-Za-z0-9_-]{16,})/);
  await page.goto(link);
  await expect(page.getByRole("heading", { name: fa.device.title }).first()).toBeVisible();
  await verifyDevice(page, request, person.phone);
  await expect(page.getByRole("heading", { level: 1 })).toContainText(fa.offer.title);
  await expectAccessible(page);
  await page.getByRole("button", { name: fa.offer.accept }).click();
  await expect(page.getByText(fa.offer.accepted)).toBeVisible();
});

test("the language switch keeps the page", async ({ page, request }) => {
  const slug = await openAd(request);
  await page.goto(`/j/${slug}`);
  await page
    .getByRole("button", { name: /English|زبان|Language/ })
    .first()
    .click();
  await page
    .getByRole("menuitem", { name: /English/ })
    .first()
    .click();
  await page.waitForURL(new RegExp(`/en/j/${slug}`));
  await expect(page.locator("html")).toHaveAttribute("dir", "ltr");
});

/** The newest code Core texted to `phone` once it differs from `old` (texts come newest first). */
async function newCode(page: Page, request: APIRequestContext, phone: string, old: string): Promise<string> {
  for (let tries = 0; tries < 40; tries++) {
    const code = await texted(request, phone, /\b(\d{6})\b/);
    if (code !== old) return code;
    await page.waitForTimeout(500);
  }
  throw new Error(`no new code reached ${phone}`);
}

/** The device check on an offer or documents link: the phone, then the code Core texts it. */
async function verifyDevice(page: Page, request: APIRequestContext, phone: string) {
  const old = await texted(request, phone, /\b(\d{6})\b/);
  await page.locator("input[name=phone]").fill(phone);
  await page.locator("form button[type=submit]").first().click();
  await page.locator("input[name=code]").fill(await newCode(page, request, phone, old));
  await page.locator("form button[type=submit]").first().click();
}
