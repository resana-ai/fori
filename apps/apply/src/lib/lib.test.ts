import { describe, expect, it } from "vitest";
import { isProblem, problemCode } from "./api/problem";
import { formatter } from "./format";

describe("problems", () => {
  it("reads the API's snake_case code, else a generic one", () => {
    expect(problemCode({ type: "t", status: 409, code: "slot_full" })).toBe("slot_full");
    expect(problemCode({ type: "t", status: 409 })).toBe("error");
    expect(problemCode(undefined)).toBe("error");
    expect(isProblem("nope")).toBe(false);
  });
});

describe("formatter", () => {
  it("formats numbers, money and dates per locale and shows a dash for nothing", () => {
    const fa = formatter("fa");
    const en = formatter("en");
    expect(fa.digits(12)).toBe("۱۲");
    expect(en.number(1250)).toBe("1,250");
    expect(fa.money(null)).toBe("—");
    expect(en.money(150_000)).toMatch(/15,000/);
    expect(en.money({ amount: 150_000 })).toMatch(/15,000/);
    expect(fa.percent(null)).toBe("—");
    expect(en.percent(0.5)).toMatch(/50/);
    for (const fn of [fa.date, fa.dateTime, fa.time]) {
      expect(fn(null)).toBe("—");
      expect(fn("2026-11-01T06:30:00Z")).not.toBe("—");
    }
  });
});
