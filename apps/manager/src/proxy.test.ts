import { NextRequest } from "next/server";
import { describe, expect, it } from "vitest";
import { SESSION_COOKIE } from "./lib/constants";
import proxy from "./proxy";

describe("proxy", () => {
  it("sends signed-out people to sign-in with the page to come back to", () => {
    const response = proxy(new NextRequest("http://localhost/en/today/slt_1?x=1"));
    expect(response.status).toBe(307);
    const location = new URL(response.headers.get("location") ?? "");
    expect(location.pathname).toBe("/api/auth/login");
    expect(location.searchParams.get("returnTo")).toBe("/en/today/slt_1?x=1");
  });

  it("lets public pages and signed-in people through to the locale routing", () => {
    // next-intl serves the default locale without a prefix: an internal rewrite to /fa/…
    const home = proxy(new NextRequest("http://localhost/"));
    expect(home.headers.get("x-middleware-rewrite")).toMatch(/\/fa\/?$/);
    const signedIn = new NextRequest("http://localhost/applications", { headers: { cookie: `${SESSION_COOKIE}=t` } });
    expect(proxy(signedIn).headers.get("x-middleware-rewrite")).toMatch(/\/fa\/applications$/);
    const english = proxy(
      new NextRequest("http://localhost/en/dashboard", { headers: { cookie: `${SESSION_COOKIE}=t` } }),
    );
    expect(english.status).toBe(200);
    expect(english.headers.get("location")).toBeNull();
  });
});
