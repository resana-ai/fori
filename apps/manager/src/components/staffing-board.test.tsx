import { screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { StaffingBoard, StaffingCell } from "@/lib/staffing";
import { MESSAGES, renderUI } from "@/test/intl";
import { RiskLegend, StaffingMatrix } from "./staffing-board";

vi.mock("@/i18n/navigation", () => ({
  Link: ({ href, children, ...props }: { href: string; children: React.ReactNode }) => (
    <a href={href} {...props}>
      {children}
    </a>
  ),
}));

const cell = (
  branch: string,
  requisition: string,
  headcount: number,
  filled: number,
  inProgress: number,
  risk: StaffingCell["risk"],
  extra: Partial<StaffingCell> = {},
): StaffingCell => ({
  branch_id: branch,
  requisition_id: requisition,
  opening_id: `opn_${branch}_${requisition}`,
  status: "open",
  headcount,
  filled,
  gap: headcount - filled,
  in_progress: inProgress,
  waiting: inProgress,
  interviewing: 0,
  offered: 0,
  risk,
  ...extra,
});

const board: StaffingBoard = {
  today: "2026-11-12",
  slot_days: 7,
  requisitions: [
    {
      id: "req_1",
      title: "صندوقدار",
      employment_type: "part_time",
      deadline: "2026-11-17",
      days_left: 5,
      headcount: 7,
      filled: 3,
      gap: 4,
      in_progress: 3,
    },
    {
      id: "req_2",
      title: "انباردار",
      employment_type: "full_time",
      deadline: null,
      days_left: null,
      headcount: 2,
      filled: 2,
      gap: 0,
      in_progress: 0,
    },
  ],
  branches: [
    {
      id: "br_a",
      name: "صادقیه",
      code: "SDG-01",
      city: "تهران",
      region_id: null,
      free_seats: 6,
      headcount: 5,
      filled: 1,
      gap: 4,
      in_progress: 1,
    },
    {
      id: "br_b",
      name: "تجریش",
      code: "TJR-02",
      city: null,
      region_id: null,
      free_seats: 0,
      headcount: 4,
      filled: 4,
      gap: 0,
      in_progress: 2,
    },
  ],
  cells: [
    cell("br_a", "req_1", 5, 1, 1, "thin", { offered: 1, status: "paused" }),
    cell("br_b", "req_1", 2, 2, 2, "covered"),
    cell("br_b", "req_2", 2, 2, 0, "covered"),
  ],
  totals: { headcount: 9, filled: 5, gap: 4, in_progress: 3, branches_short: 1, empty: 0, thin: 1 },
};

const s = MESSAGES.fa.staffing;

describe("staffing board", () => {
  it("lays branches against requisitions with seats, pipeline and state in every cell", () => {
    renderUI(<StaffingMatrix board={board} />);
    const table = screen.getByRole("table", { name: s.title });
    const headers = within(table).getAllByRole("columnheader");
    expect(headers.map((header) => header.textContent)).toEqual([
      s.branch,
      "صندوقدار۳ از ۷ · ۵ روز مانده",
      "انباردار۲ از ۲",
      s.gap,
    ]);
    expect(within(table).getByRole("link", { name: "صندوقدار" })).toHaveAttribute("href", "/requisitions/req_1");

    const rows = within(table).getAllByRole("row").slice(1);
    const first = within(rows[0] as HTMLElement);
    expect(first.getByRole("rowheader")).toHaveTextContent("صادقیهتهران · ۶ جای خالی مصاحبه تا ۷ روز");
    expect(first.getByRole("link", { name: "صادقیه" })).toHaveAttribute("href", "/branches/br_a");
    const thin = first.getByRole("link", { name: /۱ از ۵/ });
    expect(thin).toHaveAttribute("href", "/applications?branch_id=br_a");
    expect(thin).toHaveAttribute("data-risk", "thin");
    expect(thin).toHaveTextContent(s.risk.thin);
    expect(thin).toHaveTextContent("۱ نفر در راه· ۱ پیشنهاد· آگهی متوقف");
    expect(thin.querySelector("span[aria-hidden] > span")).toHaveStyle({ width: "20%" });
    // the branch has no share in the second requisition; its gap closes the row
    expect(first.getByLabelText(s.noOpening)).toHaveTextContent("—");
    expect(first.getAllByRole("cell").at(-1)).toHaveTextContent("۴");

    const second = within(rows[1] as HTMLElement);
    expect(second.getByRole("rowheader")).toHaveTextContent("تجریشبدون وقت مصاحبه‌ی خالی تا ۷ روز");
    // names are data in their own script: isolated, so they never reorder the words around them
    expect(first.getByRole("rowheader").querySelectorAll("bdi")).toHaveLength(2);
    const covered = second.getAllByRole("link", { name: /۲ از ۲/ });
    expect(covered).toHaveLength(2);
    expect(covered[0]).toHaveTextContent(s.risk.covered);
    expect(covered[1]).toHaveTextContent("کسی در راه نیست");
    expect(covered[0]?.querySelector("span[aria-hidden] > span")).toHaveStyle({ width: "100%" });
    expect(second.getAllByRole("cell").at(-1)).toHaveTextContent("۰");
  });

  it("explains each state by the rule behind it, worst first", () => {
    const { container } = renderUI(<RiskLegend />);
    const rows = [...container.querySelectorAll("dl > div")];
    expect(rows.map((row) => row.querySelector("dt")?.textContent)).toEqual([
      s.risk.empty,
      s.risk.thin,
      s.risk.on_track,
      s.risk.covered,
    ]);
    expect(rows[0]?.querySelector("dd")).toHaveTextContent(s.rule.empty);
  });

  it("reads in English and says when a deadline has passed", () => {
    const late = {
      ...board,
      requisitions: board.requisitions.map((r) => (r.id === "req_1" ? { ...r, days_left: -2 } : r)),
    };
    renderUI(<StaffingMatrix board={late} />, "en");
    const e = MESSAGES.en.staffing;
    expect(screen.getByRole("table", { name: e.title })).toBeInTheDocument();
    expect(screen.getByText(/3 of 7 · past the deadline/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /1 of 5/ })).toHaveTextContent("1 in the pipeline· 1 offer· ad paused");
    expect(screen.getByText("6 free interview seats in 7 days", { exact: false })).toBeInTheDocument();
  });
});
