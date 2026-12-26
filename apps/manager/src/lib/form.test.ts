import { describe, expect, it } from "vitest";
import { flag, int, list, rials, text } from "./form";

const data = (fields: Record<string, string | string[]>) => {
  const form = new FormData();
  for (const [key, value] of Object.entries(fields)) for (const v of [value].flat()) form.append(key, v);
  return form;
};

describe("form fields", () => {
  it("reads text, flags, numbers and lists the way people type them", () => {
    const form = data({ name: "  مهدیس  ", empty: " ", on: "on", count: "۱٬۲۵۰", money: "۱۵۰۰۰", ids: ["a", "", "b"] });
    expect(text(form, "name")).toBe("مهدیس");
    expect(text(form, "empty")).toBeUndefined();
    expect(text(form, "missing")).toBeUndefined();
    expect(flag(form, "on")).toBe(true);
    expect(flag(form, "name")).toBe(false);
    expect(int(form, "count")).toBe(1250);
    expect(int(form, "name")).toBeUndefined();
    expect(int(form, "missing")).toBeUndefined();
    expect(rials(form, "money")).toBe(150_000);
    expect(rials(form, "missing")).toBeUndefined();
    expect(list(form, "ids")).toEqual(["a", "b"]);
  });
});
