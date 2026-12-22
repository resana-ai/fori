/** How a cell stands, by a plain rule over its counts (see the API's staffing service). */
export type Risk = "covered" | "on_track" | "thin" | "empty";

/** One branch's share of one open requisition. */
export interface StaffingCell {
  branch_id: string;
  requisition_id: string;
  opening_id: string;
  status: string;
  headcount: number;
  filled: number;
  gap: number;
  in_progress: number;
  waiting: number;
  interviewing: number;
  offered: number;
  risk: Risk;
}

interface Sums {
  headcount: number;
  filled: number;
  gap: number;
  in_progress: number;
}

export interface StaffingBranch extends Sums {
  id: string;
  name: string;
  code: string;
  city: string | null;
  region_id: string | null;
  /** Free interview and trial seats in the coming days. */
  free_seats: number;
}

export interface StaffingRequisition extends Sums {
  id: string;
  title: string;
  employment_type: string;
  deadline: string | null;
  days_left: number | null;
}

export interface StaffingBoard {
  today: string;
  slot_days: number;
  requisitions: StaffingRequisition[];
  branches: StaffingBranch[];
  cells: StaffingCell[];
  totals: Sums & { branches_short: number; empty: number; thin: number };
}

export const RISKS: readonly Risk[] = ["empty", "thin", "on_track", "covered"];

/** Cells by `branch:requisition`, for the matrix to look each one up. */
export function indexCells(cells: readonly StaffingCell[]): Map<string, StaffingCell> {
  return new Map(cells.map((cell) => [`${cell.branch_id}:${cell.requisition_id}`, cell]));
}

/** The filled share of a cell's seats, between 0 and 1. */
export function coverage(cell: Pick<StaffingCell, "headcount" | "filled">): number {
  if (cell.headcount <= 0) return 1;
  return Math.max(0, Math.min(1, cell.filled / cell.headcount));
}

/** `?short=1` shows only what still misses people. */
export function onlyShort(value: string | string[] | undefined): boolean {
  return (Array.isArray(value) ? value[0] : value) === "1";
}
