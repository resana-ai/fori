import { expect, it } from "vitest";
import { formatter } from "./format";

const slot = { starts_at: "2026-12-29T21:00:00Z", display: "چهارشنبه، ساعت ۰۰:۳۰" };

it("keeps the advertised Tehran time across midnight in both languages", () => {
  expect(formatter("fa").slot(slot)).toBe(slot.display);
  const english = formatter("en").slot(slot);
  expect(english).toMatch(/Wed.*00:30/);
  expect(english).not.toMatch(/[\u0600-\u06ff]/);
});

it("keeps the server's copy when a legacy response has no usable timestamp", () => {
  expect(formatter("en").slot({ ...slot, starts_at: "" })).toBe(slot.display);
});
