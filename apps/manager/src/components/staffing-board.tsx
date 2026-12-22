import { Badge, type BadgeTone } from "@resana/ui/badge";
import { cn } from "@resana/ui/cn";
import { Table, TBody, TD, TH, THead, TR } from "@resana/ui/table";
import { CircleAlert, CircleCheck, type LucideIcon, TriangleAlert, Users } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { AppLink } from "@/components/app-link";
import { formatter } from "@/lib/format";
import { coverage, indexCells, type Risk, RISKS, type StaffingBoard, type StaffingCell } from "@/lib/staffing";

/** Each state has an icon and a word; the colour only repeats what they say. */
const LOOK: Record<Risk, { icon: LucideIcon; tone: BadgeTone; fill: string; track: string }> = {
  empty: { icon: CircleAlert, tone: "danger", fill: "bg-danger", track: "bg-danger-soft" },
  thin: { icon: TriangleAlert, tone: "warning", fill: "bg-warning", track: "bg-warning-soft" },
  on_track: { icon: Users, tone: "info", fill: "bg-product", track: "bg-product-soft" },
  covered: { icon: CircleCheck, tone: "success", fill: "bg-success", track: "bg-success-soft" },
};

export function RiskBadge({ risk }: { risk: Risk }) {
  const t = useTranslations("staffing");
  const Icon = LOOK[risk].icon;
  return (
    <Badge tone={LOOK[risk].tone}>
      <Icon aria-hidden />
      {t(`risk.${risk}`)}
    </Badge>
  );
}

/** What the four states mean, in the words of the rule behind them. */
export function RiskLegend() {
  const t = useTranslations("staffing");
  return (
    <dl className="grid gap-x-6 gap-y-3 sm:grid-cols-2 xl:grid-cols-4">
      {RISKS.map((risk) => (
        <div key={risk} className="flex flex-col items-start gap-1.5">
          <dt>
            <RiskBadge risk={risk} />
          </dt>
          <dd className="text-xs text-muted">{t(`rule.${risk}`)}</dd>
        </div>
      ))}
    </dl>
  );
}

function Cell({ cell }: { cell: StaffingCell }) {
  const t = useTranslations("staffing");
  const f = formatter(useLocale());
  const look = LOOK[cell.risk];
  const label = t("seats", { filled: cell.filled, headcount: cell.headcount });
  return (
    <AppLink
      href={`/applications?branch_id=${cell.branch_id}`}
      data-risk={cell.risk}
      className="group flex min-w-36 flex-col gap-1.5 rounded-control p-1.5 outline-none hover:bg-surface-2 focus-visible:outline-2 focus-visible:outline-ring"
    >
      <span className="flex items-center justify-between gap-2">
        <span className="tabular whitespace-nowrap text-sm font-semibold">{label}</span>
        <RiskBadge risk={cell.risk} />
      </span>
      <span aria-hidden className={cn("block h-1.5 overflow-hidden rounded-full", look.track)}>
        <span className={cn("block h-full rounded-full", look.fill)} style={{ width: `${coverage(cell) * 100}%` }} />
      </span>
      <span className="flex flex-wrap items-center gap-x-2 text-xs text-muted">
        <span>{t("inProgress", { count: cell.in_progress })}</span>
        {cell.offered > 0 ? <span>· {t("offered", { count: cell.offered })}</span> : null}
        {cell.status === "paused" ? <span>· {t("paused")}</span> : null}
      </span>
      <span className="sr-only">{f.percent(coverage(cell))}</span>
    </AppLink>
  );
}

/**
 * Branches down the side, open requisitions across the top: each cell says how many of its seats
 * are filled, who is still in the pipeline and how it stands. The table scrolls sideways on a phone
 * with the branch names kept in view.
 */
export function StaffingMatrix({ board }: { board: StaffingBoard }) {
  const t = useTranslations("staffing");
  const f = formatter(useLocale());
  const cells = indexCells(board.cells);
  return (
    <Table aria-label={t("title")}>
      {/* an opaque header, so the branch column can stay in view over the scrolling cells */}
      <THead className="bg-surface-2">
        <TR>
          <TH scope="col" className="sticky start-0 z-10 bg-surface-2">
            {t("branch")}
          </TH>
          {board.requisitions.map((requisition) => (
            <TH key={requisition.id} scope="col" className="h-auto py-2.5 align-bottom">
              <AppLink href={`/requisitions/${requisition.id}`} className="font-semibold text-fg hover:underline">
                <bdi>{requisition.title}</bdi>
              </AppLink>
              <span className="block pt-0.5 font-normal">
                {t("seats", { filled: requisition.filled, headcount: requisition.headcount })}
                {requisition.days_left == null
                  ? ""
                  : ` · ${requisition.days_left < 0 ? t("deadlinePassed") : t("daysLeft", { count: requisition.days_left })}`}
              </span>
            </TH>
          ))}
          <TH scope="col" className="text-end">
            {t("gap")}
          </TH>
        </TR>
      </THead>
      <TBody>
        {board.branches.map((branch) => (
          <TR key={branch.id} data-branch={branch.id}>
            <TH scope="row" className="sticky start-0 z-10 h-auto bg-surface py-3 text-sm font-normal text-fg">
              <AppLink href={`/branches/${branch.id}`} className="font-medium hover:underline">
                <bdi>{branch.name}</bdi>
              </AppLink>
              {/* the city is data in its own script; a phone keeps the name and the city only */}
              <span className="block text-xs text-muted">
                {branch.city ? <bdi>{branch.city}</bdi> : null}
                <span className={cn(branch.city ? "hidden sm:inline" : "hidden sm:block")}>
                  {branch.city ? " · " : ""}
                  {t("freeSeats", { count: branch.free_seats, days: board.slot_days })}
                </span>
              </span>
            </TH>
            {board.requisitions.map((requisition) => {
              const cell = cells.get(`${branch.id}:${requisition.id}`);
              return (
                <TD key={requisition.id} className="p-1.5 align-top">
                  {cell ? (
                    <Cell cell={cell} />
                  ) : (
                    <span className="block p-1.5 text-muted" aria-label={t("noOpening")}>
                      —
                    </span>
                  )}
                </TD>
              );
            })}
            <TD className="tabular text-end text-sm font-semibold">
              {branch.gap > 0 ? f.number(branch.gap) : <span className="font-normal text-muted">{f.number(0)}</span>}
            </TD>
          </TR>
        ))}
      </TBody>
    </Table>
  );
}
