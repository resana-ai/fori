import { describe, expect, it } from "vitest";
import { inboxQuery, type InboxParams } from "./inbox-query";

describe("branch inbox navigation", () => {
  it("opens all conversations by default and keeps only inbox filters when returning from a thread", () => {
    expect(inboxQuery({}).query).toEqual({ status: "all", limit: 20 });
    const params = {
      status: "overdue",
      q: "شعبه ۴۲ & A",
      cursor: "ZX-01_sha",
      branch_id: "br_21",
    };
    const choice = inboxQuery({ ...params, message: "private", destination: "https://invalid.example" });
    expect(choice.query).toEqual({ ...params, limit: 20 });
    const detail = new URL(choice.href("thr_1"), "http://localhost");
    expect(detail.pathname).toBe("/inbox/thr_1");
    expect(Object.fromEntries(detail.searchParams)).toEqual(params);
    const back = inboxQuery(Object.fromEntries(detail.searchParams));
    expect(back.href()).toBe("/inbox" + detail.search);
  });

  it("offers a safe first page after an invalid cursor", () => {
    const choice = inboxQuery({ cursor: "/old?cursor=1", status: "answered", q: "  HERE " });
    expect(choice.invalidCursor).toBe(true);
    expect(choice.invalidFilters).toBe(false);
    expect(choice.params).toEqual({ status: "answered", q: "HERE" });
  });

  it("refuses ambiguous filters and never forwards arbitrary query parameters", () => {
    const invalid: InboxParams[] = [
      { status: "read" },
      { status: ["open", "closed"] },
      { q: ["HQ", "branch"] },
      { q: "x".repeat(81) },
      { branch_id: "../branch" },
      { cursor: ["a", "b"] },
    ];
    for (const item of invalid) {
      const choice = inboxQuery({ ...item, token: "private", rows_from: "10", limit: "200" });
      expect(choice.invalidFilters).toBe(true);
      expect(choice.href()).toBe("/inbox");
    }
  });
});
