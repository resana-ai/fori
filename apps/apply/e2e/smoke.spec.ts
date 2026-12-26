import { expect, test } from "@playwright/test";
import { expectAccessible, openAd, verifyPhone } from "./helpers";
import { applicationBudget } from "./transfer";

test("home page is RTL, accessible and offers a lost-link form", async ({ page }) => {
  await page.goto("/");
  await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expect(page.locator("input[name=phone]")).toBeVisible();
  await expectAccessible(page);
});

test("an ad shows pay, shifts and rules with JobPosting data", async ({ page, request }) => {
  const slug = await openAd(request);
  await page.goto(`/j/${slug}`);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("صندوقدار");
  const jsonLd = await page.locator('script[type="application/ld+json"]').textContent();
  expect(JSON.parse(jsonLd ?? "{}")["@type"]).toBe("JobPosting");
  await expectAccessible(page);
});

test("apply in two minutes, then book an interview", async ({ page, request }) => {
  const transfer = applicationBudget(page);
  const slug = await openAd(request);
  await page.goto(`/j/${slug}`);
  await transfer("ad");
  await page.getByRole("link", { name: "ثبت‌نام در دو دقیقه" }).click();
  await expect(page.locator("input[name=phone]")).toBeVisible(); // the form has arrived
  await transfer("phone");
  await expectAccessible(page);
  await verifyPhone(page, undefined, "", () => transfer("code"));
  await page.locator("input[name=name]").fill("آزمون خودکار");
  await page.locator("input[name=shifts]").first().check();
  await page.locator("input[name=shift_coverage]").fill("۵");
  await page.locator("input[name=legal_age_band][value=adult]").check();
  await expectAccessible(page);
  await transfer("answers");
  await page.getByRole("button", { name: "ارسال درخواست" }).click();
  await expect(page).toHaveURL(/\/me\/[^/?]+\?notice=applied/);
  await expect(page.getByRole("status")).toContainText("درخواست شما ثبت شد");
  await transfer("receipt");
  await expectAccessible(page);
  await page.getByRole("button", { name: "رزرو" }).first().click();
  await expect(page).toHaveURL(/notice=booked/);
  await expect(page.getByText("مصاحبه گروهی شما")).toBeVisible();
  // the branch manager scans this to check the applicant in
  const qr = page.getByRole("img", { name: "کد QR حضور در شعبه" });
  await expect(qr).toBeVisible();
  expect(await qr.evaluate((img: HTMLImageElement) => img.naturalWidth)).toBeGreaterThan(0); // decoded
  await expectAccessible(page);
});

test("a wrong answer can be fixed once, then the rules run again", async ({ page, request }) => {
  const slug = await openAd(request);
  await page.goto(`/j/${slug}`);
  await page.getByRole("link", { name: "ثبت‌نام در دو دقیقه" }).click();
  await verifyPhone(page);
  await page.locator("input[name=name]").fill("آزمون اصلاح");
  await page.locator("input[name=shifts]").first().check();
  await page.locator("input[name=shift_coverage]").fill("۱"); // fewer shifts than the ad needs
  await page.locator("input[name=legal_age_band][value=adult]").check();
  await page.getByRole("button", { name: "ارسال درخواست" }).click();
  await expect(page).toHaveURL(/\/me\/[^/?]+\?notice=applied/);
  await page.getByRole("link", { name: "اصلاح پاسخ‌ها" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("اصلاح پاسخ‌ها");
  // by role: Next keeps the visited apply form hidden in the page for the back button
  const coverage = page.getByRole("textbox", { name: "چند شیفت در هفته؟" });
  await expect(coverage).toHaveValue("1"); // the answer as it stands
  await expectAccessible(page);
  await coverage.fill("۵");
  await page.getByRole("button", { name: "ارسال و بررسی دوباره" }).click();
  await expect(page).toHaveURL(/notice=answers_fixed/);
  await expect(page.getByRole("status")).toContainText("پاسخ‌های شما اصلاح شد");
  await expect(page.getByRole("link", { name: "اصلاح پاسخ‌ها" })).toHaveCount(0); // only once
});

test("ads read left to right in English", async ({ page, request }) => {
  const slug = await openAd(request, "باریستا");
  await page.goto(`/en/j/${slug}`);
  await expect(page.locator("html")).toHaveAttribute("dir", "ltr");
  await expect(page.getByRole("link", { name: "Apply in two minutes" })).toBeVisible();
});

test("unknown links explain themselves", async ({ page }) => {
  await page.goto("/me/0000000000000000");
  await expect(page.getByText("این لینک دیگر کار نمی‌کند")).toBeVisible();
  await expectAccessible(page);
});
