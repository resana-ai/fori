import { NextRequest, NextResponse } from "next/server";
import { describe, expect, it } from "vitest";
import { keepInternal } from "./keep-internal";

const rewrite = (target?: string) => {
  const response = NextResponse.next();
  if (target) response.headers.set("x-middleware-rewrite", target);
  return response;
};

describe("keepInternal", () => {
  it("points a rewrite on this host at the server's own origin", () => {
    const request = new NextRequest("http://localhost:3000/today?x=1");
    const out = keepInternal(rewrite("http://localhost:3000/fa/today?x=1"), request);
    expect(out.headers.get("x-middleware-rewrite")).toBe("http://localhost:3000/fa/today?x=1");
  });

  it("leaves rewrites to other hosts and plain responses alone", () => {
    const request = new NextRequest("http://localhost:3000/");
    expect(keepInternal(rewrite("https://cdn.example/x"), request).headers.get("x-middleware-rewrite")).toBe(
      "https://cdn.example/x",
    );
    expect(keepInternal(rewrite(), request).headers.get("x-middleware-rewrite")).toBeNull();
  });
});
