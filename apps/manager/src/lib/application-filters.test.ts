import { it, expect } from "vitest";
import { chosen, destination } from "./application-filters";
it("restores branch, role, status, order and query while dropping the old cursor", () => {
  const values = {
    q: "Ali & Sara",
    status: "interviewed",
    branch_id: "br_2",
    requisition_id: "req_4",
    sort: "newest",
  };
  const link = destination({
    filters: { ...values, cursor: "expired", external: true },
  });
  expect(Object.fromEntries(new URL(link, "https://test.invalid").searchParams)).toEqual(values);
});
it("keeps a selection the person may not open without exposing its name", () => {
  expect(chosen("r_hidden", null, "Selected role")).toEqual({ id: "r_hidden", label: "Selected role" });
  expect(chosen("r", { id: "r", label: "Barista" }, "Selected role")?.label).toBe("Barista");
  expect(chosen(undefined, null, "Selected role")).toBeNull();
});
