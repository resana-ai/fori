import { describe, expect, it } from "vitest";
import { coverage, indexCells, onlyShort, RISKS, type StaffingCell } from "./staffing";

const cell = (branch: string, requisition: string, headcount: number, filled: number): StaffingCell => ({
  branch_id: branch,
  requisition_id: requisition,
  opening_id: `opn_${branch}_${requisition}`,
  status: "open",
  headcount,
  filled,
  gap: Math.max(0, headcount - filled),
  in_progress: 0,
  waiting: 0,
  interviewing: 0,
  offered: 0,
  risk: "empty",
});

describe("staffing board helpers", () => {
  it("finds a cell by its branch and requisition", () => {
    const cells = indexCells([cell("a", "r1", 2, 1), cell("b", "r1", 3, 0)]);
    expect(cells.get("a:r1")?.filled).toBe(1);
    expect(cells.get("b:r1")?.headcount).toBe(3);
    expect(cells.get("a:r2")).toBeUndefined();
  });

  it("reads the filled share of the seats, never outside 0 to 1", () => {
    expect(coverage(cell("a", "r", 4, 1))).toBe(0.25);
    expect(coverage(cell("a", "r", 2, 2))).toBe(1);
    expect(coverage(cell("a", "r", 2, 5))).toBe(1);
    expect(coverage(cell("a", "r", 0, 0))).toBe(1);
    expect(coverage({ headcount: 3, filled: -1 })).toBe(0);
  });

  it("lists the risks from the worst to the best and reads ?short=", () => {
    expect(RISKS).toEqual(["empty", "thin", "on_track", "covered"]);
    expect([onlyShort("1"), onlyShort(["1", "0"]), onlyShort("0"), onlyShort(undefined)]).toEqual([
      true,
      true,
      false,
      false,
    ]);
  });
});
