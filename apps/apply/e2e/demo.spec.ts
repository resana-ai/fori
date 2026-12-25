import { expect, test } from "@playwright/test";
import { openAd, verifyPhone } from "./helpers";

/** README media for the candidate side: the ad, the apply form and the portal. Demo data only. */
const MEDIA = "../../docs/media";

test.describe("mobile screenshots", () => {
  test.use({ viewport: { width: 412, height: 915 }, deviceScaleFactor: 2.625, isMobile: true });

  for (const colorScheme of ["light", "dark"] as const) {
    test(`ad (${colorScheme})`, async ({ page, request }) => {
      await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
      await page.goto(`/j/${await openAd(request)}`);
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
      await page.screenshot({ path: `${MEDIA}/mobile-ad-${colorScheme}.png` });
    });
  }

  test("ad in English", async ({ page, request }) => {
    await page.emulateMedia({ colorScheme: "light", reducedMotion: "reduce" });
    await page.goto(`/en/j/${await openAd(request, "باریستا")}`);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await page.screenshot({ path: `${MEDIA}/mobile-ad-en.png` });
  });
});

/** Each flow saves its video as test-results/videos/<name>.webm; docs/make-gifs.sh converts it. */
test.describe("flows", () => {
  test("demo-apply: from the ad to a booked interview", async ({ page, request }) => {
    await page.goto(`/j/${await openAd(request)}`);
    await page.waitForTimeout(800);
    await page.getByRole("link", { name: "ثبت‌نام در دو دقیقه" }).click();
    await verifyPhone(page);
    await page.locator("input[name=name]").fill("نسترن فرهادی");
    await page.locator("input[name=shifts]").first().check();
    await page.locator("input[name=shift_coverage]").fill("۴");
    await page.locator("input[name=legal_age_band][value=adult]").check();
    await page.getByRole("button", { name: "ارسال درخواست" }).click();
    await expect(page).toHaveURL(/\/me\//);
    await page.screenshot({ path: `${MEDIA}/mobile-portal.png` });
    await page.getByRole("button", { name: "رزرو" }).first().click();
    await expect(page.getByText("مصاحبه گروهی شما")).toBeVisible();
    await page.waitForTimeout(1500);
    const video = page.video();
    await page.close();
    await video?.saveAs("test-results/videos/demo-apply.webm");
  });
});
