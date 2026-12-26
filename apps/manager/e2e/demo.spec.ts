import { expect, test } from "@playwright/test";
import { signIn } from "./helpers";

/**
 * README media (docs.yml → docs/media): the English console in light and dark, on a desktop and a
 * phone, and one recording per main scenario of the product doc. Demo data only (make seed-demo);
 * never real people. The README shows the screenshots; names and titles in them are whatever the
 * demo data holds.
 */
const MEDIA = "../../docs/media";

test.describe("screenshots", () => {
  test.use({ viewport: { width: 1280, height: 800 }, deviceScaleFactor: 2 });

  for (const colorScheme of ["light", "dark"] as const) {
    test(`home (${colorScheme})`, async ({ page }) => {
      await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
      await signIn(page, "owner", "/en/dashboard");
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
      await page.screenshot({ path: `${MEDIA}/screenshot-${colorScheme}.png` });
    });
  }

  test("staffing board, applicants, a requisition, branches and reports", async ({ page }) => {
    await page.emulateMedia({ colorScheme: "light", reducedMotion: "reduce" });
    await signIn(page, "owner", "/en/staffing");
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await page.screenshot({ path: `${MEDIA}/screenshot-staffing.png`, fullPage: true });
    for (const [path, name] of [
      ["/en/applications", "screenshot-applications"],
      ["/en/branches", "screenshot-branches"],
      ["/en/reports", "screenshot-reports"],
    ] as const) {
      await page.goto(path);
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
      await page.waitForLoadState("networkidle");
      await page.screenshot({ path: `${MEDIA}/${name}.png` });
    }
    await page.goto("/en/requisitions");
    await page.locator("tbody tr").first().getByRole("link").first().click();
    await page.waitForURL(/\/requisitions\/req_/);
    await page.waitForLoadState("networkidle");
    await page.screenshot({ path: `${MEDIA}/screenshot-requisition.png` });
  });
});

test.describe("mobile", () => {
  test.use({ viewport: { width: 412, height: 915 }, deviceScaleFactor: 2.625, isMobile: true });

  test("today and the staffing board on a phone", async ({ page }) => {
    await signIn(page, "manager", "/en/today");
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await page.screenshot({ path: `${MEDIA}/mobile-today.png` });
    await page.goto("/en/staffing");
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await page.screenshot({ path: `${MEDIA}/mobile-staffing.png` });
  });
});

/** Each flow saves its video as test-results/videos/<name>.webm; docs/make-gifs.sh converts it. */
test("demo-review: a recruiter opens an application from the list", async ({ page }) => {
  await signIn(page, "owner", "/applications");
  await page.waitForTimeout(800);
  await page.getByRole("link", { name: "مهدیس", exact: true }).first().click();
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await page.waitForTimeout(1500); // let the final state stay on screen in the GIF
  const video = page.video();
  await page.close();
  await video?.saveAs("test-results/videos/demo-review.webm");
});

test("demo-requisition: HQ checks a requisition's ads", async ({ page }) => {
  await signIn(page, "hq", "/requisitions");
  await page.waitForTimeout(800);
  await page.getByRole("link", { name: "صندوقدار" }).first().click();
  await expect(page.getByText(/\/j\//).first()).toBeVisible();
  await page.waitForTimeout(1500);
  const video = page.video();
  await page.close();
  await video?.saveAs("test-results/videos/demo-requisition.webm");
});
