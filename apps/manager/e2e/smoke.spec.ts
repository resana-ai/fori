import { expect, test } from "@playwright/test";
import { expectAccessible, signIn } from "./helpers";

test("landing page is RTL, accessible and leads to sign-in", async ({ page }) => {
  await page.goto("/");
  await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expectAccessible(page);
});

test("signed-out people are sent to «Sign in with Resana»", async ({ page }) => {
  await page.goto("/applications");
  await page.waitForURL((url) => url.pathname === "/signin"); // Resana Core's own page
  await expect(page.locator('form[action="/signin"] input[name=email]')).toBeVisible();
});

test("a branch manager runs today's interviews", async ({ page }) => {
  await signIn(page, "manager", "/today");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expectAccessible(page);
});

test("HQ opens a requisition and sees its public ads", async ({ page }) => {
  await signIn(page, "hq", "/requisitions");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await page.getByRole("link", { name: "صندوقدار" }).first().click();
  await expect(page.getByText(/\/j\/sdg-01-/).first()).toBeVisible();
  await expectAccessible(page);
});

test("a recruiter reviews an application", async ({ page }) => {
  await signIn(page, "hq", "/applications");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expectAccessible(page);
  await page.getByRole("link", { name: "مهدیس", exact: true }).first().click();
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expect(page.getByText("مهدیس").first()).toBeVisible();
  await expectAccessible(page);
});

test("the staffing board lays branches against open requisitions", async ({ page }) => {
  await signIn(page, "hq", "/staffing");
  await expect(page.getByRole("heading", { level: 1, name: /تابلوی تأمین نیرو|Staffing board/ })).toBeVisible();
  const table = page.getByRole("table");
  await expect(table.getByRole("columnheader").first()).toBeVisible();
  await expect(table.locator("tbody tr[data-branch]").first()).toBeVisible();
  await expect(table.locator("a[data-risk]").first()).toBeVisible();
  await expectAccessible(page);
  await page.getByRole("link", { name: /^(فقط کمبوددارها|Only short)$/ }).click();
  await page.waitForURL(/short=1/);
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
});

for (const path of ["/dashboard", "/offers", "/inbox", "/tasks", "/branches", "/reports"]) {
  test(`${path} renders for the owner and is accessible`, async ({ page }) => {
    await signIn(page, "owner", path);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await expectAccessible(page);
  });
}

test("the console works in English, left to right", async ({ page }) => {
  await signIn(page, "owner", "/en/dashboard");
  await expect(page.locator("html")).toHaveAttribute("dir", "ltr");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
});
