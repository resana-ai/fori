// Run from tests/local/test_resume_browser.py. No URLs, proof, phone or challenge in output.
import { spawn } from "node:child_process";
import { once } from "node:events";
import { readFileSync } from "node:fs";
import { createServer } from "node:net";
import { join, resolve } from "node:path";
import assert from "node:assert/strict";
import { chromium, expect } from "@playwright/test";

import { checkCalendar, checkPoster } from "./entry.mjs";
const { port, phone, otherPhone, digits, sid, slug, poster } = JSON.parse(readFileSync(0, "utf8"));
const holder = createServer();
holder.listen(0, "localhost");
await once(holder, "listening");
const webPort = holder.address().port;
await new Promise((done) => holder.close(done));
const base = "http://localhost:" + webPort;
const child = spawn(process.execPath, ["server.js"], {
  cwd: resolve(".next/standalone/apps/apply"),
  env: {
    HOSTNAME: "localhost",
    PORT: String(webPort),
    API_INTERNAL_URL: "http://127.0.0.1:" + port,
    APP_URL: base,
    NEXT_TELEMETRY_DISABLED: "1",
  },
  stdio: "ignore",
});

const wait = expect.configure({ timeout: 10000 });
let browser;
let stage = "start";
const label = "Alex Arman";
const errors = [];
const progress = [];
const invitation = "/apply/" + slug + "?session=" + sid + "&src=walk_in";
const phoneLink = base + "/en/j/" + slug + "?src=phone_call";

async function capture(page, name) {
  if (!process.env.FORI_BROWSER_SHOTS) return;
  await page.evaluate(() => document.fonts.ready.then(() => window.scrollTo(0, 0)));
  await page.screenshot({
    path: join(process.env.FORI_BROWSER_SHOTS, name + ".png"),
    fullPage: true,
    animations: "disabled",
  });
}

async function visit(locale, enabled, fresh = false, number = phone) {
  const context = await browser.newContext({
    javaScriptEnabled: enabled,
    locale: locale === "en" ? "en-US" : "fa-IR",
    viewport: { width: 375, height: 812 },
    hasTouch: true,
  });
  const page = await context.newPage();
  page.setDefaultTimeout(10000);
  page.on("pageerror", () => errors.push("page error"));
  page.on("response", (response) => {
    if (response.request().method() === "POST" || response.request().isNavigationRequest()) {
      progress.push(response.status());
    }
  });
  await page.route("**/*", (route) =>
    route
      .request()
      .url()
      .startsWith(base + "/")
      ? route.continue()
      : route.abort(),
  );
  stage = locale + "-invitation";
  if (fresh) {
    await page.goto(phoneLink);
    await page.locator('a[href*="/apply?src=phone_call"]').first().tap();
  } else {
    await page.goto(base + (locale === "en" ? "/en" : "") + invitation);
  }
  await wait(page.locator("input[name=phone]")).toBeVisible();
  const initial = await page.content();
  assert(!initial.includes(label));
  assert(!initial.includes("otv_"));
  assert.equal(await page.locator("html").getAttribute("lang"), locale);
  stage = locale + "-phone";
  await page.locator("[name=phone]").fill(number);
  assert(!(await page.locator("[name=continue_sms]").isChecked()));
  await page.locator("form button[type=submit]").first().tap();
  await wait(page.locator("input[name=code]")).toBeVisible();
  assert.equal(new URL(page.url()).searchParams.get("session"), fresh ? null : sid);
  stage = locale + "-code";
  await page.locator("[name=code]").fill(digits);
  await page.locator("form button[type=submit]").first().tap();
  await wait(page.locator("input[name=name]")).toBeVisible();
  stage = locale + "-answers";
  assert(!page.url().includes("otv_"));
  assert(!(await page.content()).includes("otv_"));
  assert((await context.cookies()).some((cookie) => cookie.name === "fori_proof" && cookie.httpOnly));
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth));
  for (const width of [320, 375]) {
    await page.setViewportSize({ width, height: 812 });
    assert(
      await page.evaluate(() =>
        [...document.querySelectorAll('[data-slot="steps"] p')].every((p) => p.scrollWidth <= p.clientWidth + 1),
      ),
    );
    assert(
      await page.evaluate(() =>
        [...document.querySelectorAll("form fieldset label")].every((l) => l.getBoundingClientRect().height >= 44),
      ),
    );
  }
  return page;
}

async function chooseDayShifts(page) {
  await page.locator("[name=legal_age_band][value=adult]").check();
  await page.locator("[name=shifts][value=night]").check();
  await page.locator("[name=legal_age_band][value=young_worker]").check();
  await wait(page.locator("[name=shifts][value=night]")).not.toBeVisible();
  await wait(page.locator("[name=shifts][value=morning]")).toBeVisible();
  await wait(page.locator("[data-day-only]")).toBeVisible();
}

try {
  browser = await chromium.launch({
    executablePath: process.env.CHROMIUM,
    args: ["--no-sandbox", "--disable-dev-shm-usage"],
  });
  await wait
    .poll(() =>
      fetch(base + "/api/healthz").then(
        (r) => r.ok,
        () => false,
      ),
    )
    .toBe(true);
  if (poster) {
    await checkPoster({
      browser,
      base,
      slug,
      poster,
      phone,
      digits,
      progress,
      errors,
      mark: (value) => {
        stage = value;
      },
    });
  } else {
    const plain = await browser.newPage({
      javaScriptEnabled: false,
      viewport: { width: 375, height: 812 },
    });
    await plain.route("**/*", (route) =>
      route
        .request()
        .url()
        .startsWith(base + "/")
        ? route.continue()
        : route.abort(),
    );
    await plain.goto(base + "/en" + invitation);
    await wait(plain.locator("input[name=phone]")).toBeVisible();
    await plain.close();
    const first = await visit("fa", true);
    stage = "persian-calendar";
    await checkCalendar(first);
    stage = "draft";
    await first.locator("[name=name]").fill(label);
    await first.locator("[name=shifts][value=morning]").check();
    stage = "document-and-role";
    await first.locator('[name="document:health_card"][value=getting]').check();
    await first.locator('[name="custom:1"][value=yes]').check();
    stage = "draft-save";
    await first.locator("button[value=save]").tap();
    await wait.poll(() => new URL(first.url()).searchParams.get("notice")).toBe("draft_saved");
    await first.reload();
    await wait(first.locator("[name=name]")).toHaveValue(label);
    await wait(first.locator("[name=legal_age_band]:checked")).toHaveCount(0);
    await capture(first, "fa-draft");
    stage = "fa-day-shifts";
    await chooseDayShifts(first);
    await first.context().close();
    const resumed = await visit("en", false);
    stage = "private-restore";
    await wait(resumed.locator("[name=name]")).toHaveValue(label);
    await wait(resumed.locator("[name=shifts][value=morning]")).toBeChecked();
    await wait(resumed.locator('[name="document:health_card"][value=getting]')).toBeChecked();
    await wait(resumed.locator('[name="custom:1"][value=yes]')).toBeChecked();
    await wait(resumed.locator("[name=pool]")).not.toBeChecked();
    stage = "en-day-shifts";
    await chooseDayShifts(resumed);
    await resumed.locator("[name=legal_age_band][value=adult]").check();
    await resumed.locator("[name=shifts][value=night]").uncheck();
    await wait(resumed.locator("[data-day-only]")).not.toBeVisible();
    stage = "native-date";
    await resumed.locator("[name=earliest_start_native]").fill("2030-03-07");
    if (await resumed.locator("[name=shift_coverage]").count())
      await resumed.locator("[name=shift_coverage]").fill("4");
    await capture(resumed, "en-no-script");
    stage = "no-script-submit";
    await resumed.locator("form button[type=submit]:not([value=save])").first().tap();
    await wait.poll(() => new URL(resumed.url()).searchParams.get("notice")).toBe("applied");
    assert(new URL(resumed.url()).pathname.startsWith("/en/me/"));
    assert(!(await resumed.context().cookies()).some((cookie) => cookie.name === "fori_proof"));
    stage = "closed-invitation";
    await resumed.goto(base + "/en" + invitation);
    await wait(resumed.locator('[role="alert"]')).toBeVisible();
    await wait(resumed.locator("input[name=name]")).toHaveCount(0);
    await resumed.context().close();
    const ad = await visit("en", true, true);
    stage = "new-link";
    assert(new URL(ad.url()).searchParams.get("session")?.startsWith("aps_"));
    assert.equal(new URL(ad.url()).searchParams.get("src"), "phone_call");
    await ad.locator("[name=name]").fill(label);
    await ad.locator("[name=legal_age_band][value=adult]").check();
    await ad.locator("[name=shifts][value=morning]").check();
    await ad.locator("[name=shift_coverage]").fill("5");
    await ad.locator("button[value=save]").tap();
    await wait.poll(() => new URL(ad.url()).searchParams.get("notice")).toBe("draft_saved");
    stage = "ad-restore";
    await ad.goto(phoneLink);
    await ad.locator('a[href*="/apply?src=phone_call"]').first().tap();
    await wait(ad.locator("[name=name]")).toHaveValue(label);
    await wait(ad.locator("[name=shift_coverage]")).toHaveValue("5");
    await capture(ad, "en-draft");
    stage = "return-to-existing-application";
    await ad.locator("form button[type=submit]:not([value=save])").first().tap();
    await wait.poll(() => new URL(ad.url()).searchParams.get("notice")).toBe("already_applied");
    assert(new URL(ad.url()).pathname.startsWith("/en/me/"));
    await ad.context().close();
    const other = await visit("en", false, true, otherPhone);
    stage = "minimum-age";
    await other.locator("[name=legal_age_band][value=under_15]").check();
    await wait(other.locator("button[value=save]")).not.toBeVisible();
    await wait(other.locator("[name=name]")).not.toBeVisible();
    await other.locator("button[value=remove]").tap();
    await wait(other.locator('[role="alert"]')).toContainText("We removed your draft");
    await wait(other.locator("form")).toHaveCount(0);
    assert(!new URL(other.url()).searchParams.has("session"));
    assert(!(await other.context().cookies()).some((cookie) => ["fori_draft", "fori_proof"].includes(cookie.name)));
  }
  assert(!errors.length);
  process.stdout.write(JSON.stringify({ resumed: true }));
} catch {
  process.stdout.write(JSON.stringify({ failed: stage, progress, errors }));
  process.exitCode = 1;
} finally {
  await browser?.close();
  child.kill();
}
