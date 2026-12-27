import { expect, it } from "vitest";
import { shiftPlan, prioritize, summary } from "@/lib/work-plan";

const now = Date.parse("2026-12-01T10:00:00Z");
const active = {
  id: "app/1",
  status: "interviewed",
  title: "Barista",
  branch_prefs: [{ name: "Central" }],
  phone_masked: "09••••1234",
  first_name: "نام خصوصی",
  booking: null,
  applied_at: "2026-12-01T09:00:00Z",
};

it("surfaces open decisions, skips terminal states and preserves the detail destination", () => {
  const rows = shiftPlan([active, { ...active, status: "hired" }, { ...active, status: "withdrawn" }], now);
  expect(rows).toHaveLength(1);
  expect(rows[0]?.href).toBe("/applications/app%2F1");
  expect(rows[0]?.action[0]).toBe("Record decision");
});

it("distinguishes past shifts from upcoming interviews and stale applications", () => {
  const booked = (starts_at: string) => ({ ...active, status: "booked", booking: { starts_at } });
  const rows = prioritize(
    shiftPlan(
      [
        booked("2026-12-02T10:00:01Z"),
        booked("2026-12-01T09:59:59Z"),
        booked("2026-12-02T10:00:00Z"),
        { ...active, status: "eligible", applied_at: "2026-11-28T10:00:00Z" },
      ],
      now,
    ),
  );
  expect(rows.map((row) => row.urgent)).toEqual([true, true, true, false]);
  expect(rows[1]?.action[0]).toBe("Check attendance");
  expect(rows[2]?.action[0]).toBe("Prepare interview");
});

it("shares only aggregate action counts, in both languages", () => {
  const rows = shiftPlan([active, active], now);
  for (const fa of [false, true]) {
    const output = summary(rows, fa);
    expect(output.split("\n")).toHaveLength(1);
    expect(output).toBe(rows[0]?.action[fa ? 1 : 0] + " · " + (fa ? "۲" : "2"));
    expect(output).not.toContain("نام خصوصی");
    expect(output).not.toContain("1234");
    expect(output).not.toContain(rows[0]?.id);
  }
});
