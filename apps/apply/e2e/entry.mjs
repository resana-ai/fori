// Runs only in the local integration test. The API records OTP verification
// in memory and queues recovery notices transactionally without a sender.
import { strict as assert } from "node:assert";
import { expect } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";

const wait = expect.configure({ timeout: 12000 });

export async function checkCalendar(page) {
  const trigger = page.locator("button.date-trigger");
  await wait(trigger).toBeVisible();
  await trigger.press("Enter");
  const dialog = page.getByRole("dialog");
  await wait(dialog).toBeVisible();
  const chosen = dialog.locator(".days :focus");
  const day = await chosen.getAttribute("data-iso");
  const dir = await page.locator("html").getAttribute("dir");
  await page.keyboard.press(dir === "rtl" ? "ArrowLeft" : "ArrowRight");
  const tomorrow = await chosen.getAttribute("data-iso");
  assert.equal(Date.parse(tomorrow) - Date.parse(day), 86400000);
  await page.keyboard.press("PageDown");
  assert(Date.parse(await chosen.getAttribute("data-iso")) > Date.parse(tomorrow));
  await page.keyboard.press("PageUp");
  await page.keyboard.press("Escape");
  await wait(trigger).toBeFocused();
  const input = page.locator("input[type=date]");
  await wait(input).toHaveValue("");
  await trigger.tap();
  await page.keyboard.press("ArrowDown");
  const later = await chosen.getAttribute("data-iso");
  await page.keyboard.press("Enter");
  await wait(input).toHaveValue(later);
  await wait(trigger).toBeFocused();
  await trigger.tap();
  await dialog.locator("[data-clear]").tap();
  await wait(input).toHaveValue("");
  await wait(trigger).toBeFocused();
}

export async function checkPoster({ browser, base, slug, poster, phone, digits, progress, errors, mark }) {
  const context = await browser.newContext({
    locale: "en-US",
    viewport: { width: 375, height: 812 },
    hasTouch: true,
    reducedMotion: "reduce",
  });
  const page = await context.newPage();
  page.setDefaultTimeout(12000);
  const writes = [];
  page.on("response", (response) => {
    if (response.request().method() === "POST") {
      writes.push(response.status());
      progress.push(response.status());
    }
  });
  page.on("pageerror", () => errors.push("page error"));
  await page.route("**/*", (route) =>
    route
      .request()
      .url()
      .startsWith(base + "/")
      ? route.continue()
      : route.abort(),
  );
  async function accessible() {
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    const result = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag22aa"]).analyze();
    for (const item of result.violations) errors.push(item.id);
    assert.equal(result.violations.length, 0);
  }
  mark("branch");
  const start = await page.goto(base + "/en/b/" + poster);
  assert.equal(start.status(), 200);
  assert.match(start.headers()["cache-control"], /no-store/);
  assert.match(start.headers()["content-security-policy"], /form-action 'self'/);
  assert.equal(start.headers()["referrer-policy"], "strict-origin");
  await wait(page.locator("h1")).toBeVisible();
  await accessible();
  const listing = page.locator('a[href="/en/j/' + slug + '"]');
  await listing.press("Enter");
  mark("listing");
  const json = await page.locator('script[type="application/ld+json"]').textContent();
  assert.equal(JSON.parse(json)["@type"], "JobPosting");
  await accessible();
  mark("react-roundtrip");
  const ad = page.url();
  await page.locator('a[href$="/report"]').tap();
  mark("react-report");
  await wait(page.locator('input[name="reason"]').first()).toBeVisible();
  mark("react-ready");
  await page.waitForLoadState("networkidle");
  mark("react-home-link");
  await page.locator('header a[href="/en"]').first().press("Enter");
  mark("react-home-form");
  await wait(page.locator("input[name=phone]")).toBeVisible();
  mark("react-back");
  await page.goto(ad);
  await page.locator('a[href$="/apply"]').first().tap();
  mark("phone");
  await wait(page.locator("input[name=phone]")).toBeVisible();
  await accessible();
  await page.locator("[name=phone]").fill(phone);
  // Two consecutive activations in the same task must not generate two codes.
  await page.locator("form button[type=submit]").evaluate((button) => {
    button.click();
    button.click();
  });
  await wait(page.locator("input[name=code]")).toBeVisible();
  assert.deepEqual(writes, [303]);
  await page.reload();
  await wait(page.locator("input[name=code]")).toBeVisible();
  assert.deepEqual(writes, [303]);
  mark("verification");
  await page.locator("[name=code]").fill(digits);
  await page.locator("form button[type=submit]").tap();
  await wait(page.locator("[name=name]")).toBeVisible();
  await wait(page.locator(".date-trigger")).toBeVisible();
  await accessible();
  mark("invitation-language");
  await page.locator("#language").press("Enter");
  const localized = new URL(await page.locator("#locales a[lang=fa]").getAttribute("href"), base);
  assert.equal(localized.searchParams.get("session"), new URL(page.url()).searchParams.get("session"));
  assert(!localized.search.includes("otv_"));
  await page.keyboard.press("Escape");
  await wait(page.locator("#language")).toBeFocused();
  mark("calendar");
  await checkCalendar(page);
  mark("answer");
  await page.locator("[name=name]").fill("Alex Arman");
  await page.locator("[name=legal_age_band][value=adult]").check();
  await page.locator("[name=shifts][value=morning]").check();
  await page.locator('[name="document:health_card"][value=have]').check();
  await page.locator('[name="custom:1"][value=yes]').check();
  await page.locator("[name=shift_coverage]").fill("1");
  await page
    .locator("form button[type=submit]:not([value=save])")
    .first()
    .evaluate((button) => {
      button.click();
      button.click();
    });
  await wait.poll(() => new URL(page.url()).searchParams.get("notice")).toBe("applied");
  const destination = page.url();
  assert(!destination.includes("otv_"));
  assert.equal(writes.length, 3);
  mark("return");
  await page.goBack();
  await wait(page.locator("input[name=name]")).toHaveCount(0);
  assert(!(await page.content()).includes("Alex Arman"));
  await page.goForward();
  await wait(page.locator('a[href$="/fix"]')).toBeVisible();
  assert.deepEqual(writes, [303, 303, 303]);
  mark("correct");
  await accessible();
  await page.locator('a[href$="/fix"]').tap();
  const correction = page.url();
  await wait(page.locator("[name=shift_coverage]")).toHaveValue("1");
  await accessible();
  await page.locator("[name=shift_coverage]").fill("۵");
  await page.locator("form button[type=submit]").tap();
  await wait.poll(() => new URL(page.url()).searchParams.get("notice")).toBe("answers_fixed");
  await wait(page.locator('a[href$="/fix"]')).toHaveCount(0);
  await page.reload();
  await page.goto(correction);
  await wait.poll(() => new URL(page.url()).pathname).toBe(new URL(destination).pathname);
  assert.equal(writes.length, 4);
  mark("recovery");
  await page.locator(".top > a").tap();
  await wait(page.locator("input[name=phone]")).toBeVisible();
  mark("home-accessible");
  await accessible();
  mark("home-phone");
  await page.locator("[name=phone]").fill(phone);
  await page.locator("form button[type=submit]").tap();
  mark("home-code");
  await wait(page.locator("input[name=code]")).toBeVisible();
  await page.locator("[name=code]").fill(digits);
  await page.locator("form button[type=submit]").tap();
  mark("home-delivery");
  await wait.poll(() => new URL(page.url()).searchParams.get("notice")).toBe("link_sent");
  await page.reload();
  await wait(page.locator("[role=status]")).toBeVisible();
  assert.deepEqual(writes, [303, 303, 303, 303, 303, 303]);
  mark("invalid");
  const missing = await page.goto(base + "/en/j/closed-entry");
  assert.equal(missing.status(), 404);
  await wait(page.locator("[role=alert]")).toBeVisible();
  await page.goto(base + "/en/me/0000000000000000");
  await wait(page.locator("h1")).toBeVisible();
  await accessible();
  assert.deepEqual(errors, []);
  await context.close();
}
