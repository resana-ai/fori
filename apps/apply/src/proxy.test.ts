import { NextRequest } from "next/server";
import { describe, expect, it } from "vitest";
import proxy, { config } from "./proxy";

describe("proxy", () => {
  it("routes every public page through the locale routing, the home page included", () => {
    // next-intl serves the default locale without a prefix: an internal rewrite to /fa/…
    expect(proxy(new NextRequest("http://localhost/j/sdg")).headers.get("x-middleware-rewrite")).toMatch(
      /\/fa\/j\/sdg$/,
    );
    const english = proxy(new NextRequest("http://localhost/en/j/sdg"));
    expect(english.headers.get("location")).toBeNull();
    expect(config.matcher).toContain("/");
  });
});
