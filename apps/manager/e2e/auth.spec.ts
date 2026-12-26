import { expect, test } from "@playwright/test";
import fa from "../src/i18n/messages/fa.json" with { type: "json" };
import { signIn } from "./helpers";

/** «Sign in with Resana» against Resana Core itself: the PKCE flow, sign-out and refusals. */

test("signing out ends the session in the console and at Resana", async ({ page }) => {
  await signIn(page, "owner", "/dashboard");
  await page.getByRole("button", { name: fa.shell.account }).first().click();
  await page.getByRole("menuitem", { name: fa.shell.signOut }).click();
  await page.waitForURL((url) => url.port === "3000" && url.pathname === "/");
  await page.goto("/dashboard");
  // a fresh sign-in at Core's own page: Core's session ended too
  await page.waitForURL((url) => url.pathname === "/signin");
});

test("a callback Fori did not start is refused", async ({ page }) => {
  await page.goto("/api/auth/callback?code=forged&state=forged");
  await expect(page).toHaveURL(/auth=failed/);
  await page.goto("/dashboard");
  await page.waitForURL((url) => url.pathname === "/signin");
});

test("a session Core no longer honours goes back to sign-in", async ({ page, context, baseURL }) => {
  await context.addCookies([{ name: "fori_session", value: "not-a-session", url: baseURL ?? "http://localhost:3000" }]);
  await page.goto("/applications");
  await page.waitForURL((url) => url.pathname === "/signin");
});
