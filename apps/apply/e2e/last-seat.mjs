// Invoked by apps/api/tests/local/test_last_seat_browser.py. All applicants are synthetic.
// URLs arrive over stdin so candidate tokens never appear in process arguments.
import { spawn } from "node:child_process";
import { readFileSync } from "node:fs";
import { once } from "node:events";
import { createServer } from "node:net";
import { join, resolve } from "node:path";
import { strict as assert } from "node:assert";
import { chromium, expect } from "@playwright/test";

const { port, links, slots } = JSON.parse(readFileSync(0, "utf8"));
const { portal, notices, problems } = JSON.parse(readFileSync("src/i18n/messages/fa.json", "utf8"));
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

async function capture(page, name) {
  if (!process.env.FORI_BROWSER_SHOTS) return;
  await page.evaluate(() => document.fonts.ready.then(() => window.scrollTo(0, 0)));
  await page.screenshot({
    path: join(process.env.FORI_BROWSER_SHOTS, name + ".png"),
    fullPage: true,
    animations: "disabled",
    mask: [reference(page), page.locator("figure img")],
    maskColor: "#444",
  });
}

const book = (page) => page.getByRole("button", { name: portal.slots.book, exact: true });
const reference = (page) => page.locator("[data-booking-reference]");
const location = (i) => base + "/me/" + links[i];
const wait = expect.configure({ timeout: 15000 });
let browser;
try {
  browser = await chromium.launch({
    executablePath: process.env.CHROMIUM,
    args: ["--no-sandbox", "--disable-dev-shm-usage"],
  });
  await wait
    .poll(async () =>
      fetch(base + "/api/healthz").then(
        (r) => r.ok,
        () => false,
      ),
    )
    .toBe(true);
  const pages = await Promise.all(
    links.map(async (_, index) => {
      const context = await browser.newContext({ locale: "fa-IR", viewport: { width: 390, height: 844 } });
      const page = await context.newPage();
      await page.route("**/*", (route) => (route.request().url().startsWith(base) ? route.continue() : route.abort()));
      await page.goto(location(index));
      await wait(book(page)).toHaveCount(2);
      assert.equal(await page.locator('input[name="slot_id"]').first().inputValue(), slots[0]);
      return page;
    }),
  );
  await Promise.all(pages.map((page) => book(page).first().click()));
  await Promise.all(
    pages.map((page) => wait.poll(() => new URL(page.url()).search).toMatch(/^\?(notice=booked|error=slot_full)$/)),
  );
  const winner = pages.findIndex((p) => p.url().endsWith("?notice=booked"));
  assert(winner >= 0);
  const a = pages[winner],
    b = pages[1 - winner];
  await wait(reference(a)).toBeVisible();
  const first = await reference(a).textContent();
  await a.reload();
  await wait(reference(a)).toHaveText(first);
  await wait(a.getByText(notices.booked)).toBeVisible();
  await wait(b.getByText(problems.slot_full)).toBeVisible();
  await wait(b.getByText(portal.slots.alternatives)).toBeVisible();
  await wait(book(b)).toHaveCount(1);
  assert.equal(await b.locator('input[name="slot_id"]').first().inputValue(), slots[1]);
  await wait(reference(b)).toHaveCount(0);
  for (const page of pages) {
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth));
  }
  const alternateTime = b.locator("form time");
  await wait(alternateTime).toHaveText(/۱۰:۳۰/);
  const startsAt = await alternateTime.getAttribute("datetime");
  assert(startsAt);
  await capture(a, "confirmed");
  await capture(b, "alternative");

  // Retain the seat-conflict status when switching languages. Theme and
  // language changes must not submit any reservation or confirmation.
  const appearance = b.getByRole("button", { name: "پوسته" });
  const language = b.getByRole("button", { name: "زبان" });
  for (const control of [appearance, language, book(b)]) {
    const rect = await control.boundingBox();
    assert(rect && rect.width >= 44 && rect.height >= 44);
  }
  await wait(b.locator("body")).toHaveCSS("background-color", "rgb(9, 9, 9)");
  await wait(book(b)).toHaveCSS("background-color", "rgb(246, 246, 246)");
  await wait(book(b)).toHaveCSS("color", "rgb(9, 9, 9)");
  await appearance.press("Enter");
  await b.getByRole("menuitemradio", { name: "روشن" }).press("Enter");
  await wait(b.locator("body")).toHaveCSS("background-color", "rgb(246, 246, 246)");
  await language.press("Enter");
  await b.getByRole("menuitem", { name: "English" }).press("Enter");
  await b.waitForURL((url) => url.pathname === "/en/me/" + links[1 - winner] && url.search === "?error=slot_full");
  await wait(b.locator("html")).toHaveAttribute("dir", "ltr");
  await wait(b.locator("body")).toHaveCSS("background-color", "rgb(246, 246, 246)");
  await wait(b.getByText("Choose another available time")).toBeVisible();
  await wait(alternateTime).toHaveAttribute("datetime", startsAt);
  await wait(alternateTime).toHaveText(/10:30/);
  await wait(alternateTime).not.toHaveText(/[\u0600-\u06ff]/);
  await wait(b.getByText(/Available seats · 1/)).toBeVisible();
  await wait(b.getByRole("button", { name: "Book", exact: true })).toHaveCount(1);
  await wait(reference(b)).toHaveCount(0);
  await capture(b, "alternative-en");
  await b.getByRole("button", { name: "Theme" }).click();
  await b.getByRole("menuitemradio", { name: "Dark" }).click();
  await wait(b.locator("body")).toHaveCSS("background-color", "rgb(9, 9, 9)");
  await a.goto(location(winner) + "?error=slot_full");
  await wait(reference(a)).toHaveText(first);
  await wait(a.getByText(problems.slot_full)).toHaveCount(0);
  await b.goto(location(1 - winner) + "?notice=booked");
  await wait(book(b)).toHaveCount(1);
  await wait(b.getByText(notices.booked)).toHaveCount(0);
  await wait(reference(b)).toHaveCount(0);

  // The test transport interrupts this confirmation once. No automatic retry.
  await book(b).click();
  const retry = b.getByRole("button", { name: portal.booking.retry });
  await wait(retry).toBeVisible();
  await wait(reference(b)).toHaveCount(0);
  await wait(book(b)).toHaveCount(0);
  await b.reload();
  await wait(retry).toBeVisible();
  await retry.click();
  await wait(reference(b)).toBeVisible();
  const second = await reference(b).textContent();
  assert(first && second && first !== second);
  await b.reload();
  await wait(reference(b)).toHaveText(second);
  process.stdout.write(JSON.stringify({ winner, references: [first, second] }));
} catch (error) {
  console.error(String(error.stack).replaceAll(/\/me\/[A-Za-z0-9_-]+/g, "/me/REDACTED"));
  process.exitCode = 1;
} finally {
  await browser?.close();
  child.kill();
}
