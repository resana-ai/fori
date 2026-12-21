import { Button } from "@resana/ui/button";
import { Palette, Plus } from "lucide-react";

import { PanelHeader } from "@/components/hiring-scene";
import { Card, CardContent, CardHeader, CardTitle } from "@resana/ui/card";
import { cn } from "@resana/ui/cn";
import { EmptyState } from "@resana/ui/empty-state";
import { PageHeader } from "@resana/ui/page-header";
import { SkeletonTable } from "@resana/ui/skeleton";
import { Stat } from "@resana/ui/stat";
import { getLocale, getTranslations, setRequestLocale } from "next-intl/server";
import { Suspense } from "react";
import { AppLink } from "@/components/app-link";
import { PageInsight } from "@/components/page-ai";
import { RiskLegend, StaffingMatrix } from "@/components/staffing-board";
import { api } from "@/lib/api/client";
import { unwrap } from "@/lib/api/server";
import { BRAND_ID } from "@/lib/constants";
import { formatter } from "@/lib/format";
import { onlyShort, type StaffingBoard } from "@/lib/staffing";

type Search = Record<string, string | string[] | undefined>;
type Props = { params: Promise<{ locale: string }>; searchParams: Promise<Search> };

export async function generateMetadata({ params }: Props) {
  const { locale } = await params;
  const t = await getTranslations({ locale, namespace: "staffing" });
  return { title: t("title") };
}

async function Board({ searchParams }: { searchParams: Promise<Search> }) {
  const short = onlyShort((await searchParams).short);
  const t = await getTranslations("staffing");
  const f = formatter(await getLocale());
  const board = unwrap(
    await (await api()).GET("/v1/staffing", { params: { query: { only_short: short || undefined } } }),
  ) as unknown as StaffingBoard;
  const views = [
    { href: "/staffing", label: t("all"), active: !short },
    { href: "/staffing?short=1", label: t("onlyShort"), active: short },
  ];
  return (
    <div className="flex flex-col gap-6">
      <section aria-label={t("summary")} className="grid grid-cols-2 gap-3 lg:grid-cols-5">
        <Stat label={t("totalSeats")} value={f.number(board.totals.headcount)} />
        <Stat label={t("filled")} value={f.number(board.totals.filled)} />
        <Stat label={t("gap")} value={f.number(board.totals.gap)} goodWhen="down" />
        <Stat label={t("pipeline")} value={f.number(board.totals.in_progress)} />
        <Stat
          label={t("branchesShort")}
          value={f.number(board.totals.branches_short)}
          hint={t("emptyCells", { count: board.totals.empty })}
          goodWhen="down"
        />
      </section>
      <PageInsight
        locale={f.locale}
        surface="staffing"
        task="suggest"
        title={t("title")}
        heading={f.locale === "fa" ? "نظر هوش مصنوعی: از کجا شروع کنیم" : "AI read: where to act first"}
        instruction="This is a staffing board: seats per branch and role, how many are filled and how many applicants are still in the pipeline. Say which branches and roles need action first and what kind of action, using only these counts."
        context={{
          today: board.today,
          totals: board.totals,
          roles: board.requisitions.map((req) => ({
            role: req.title,
            seats: req.headcount,
            filled: req.filled,
            gap: req.gap,
            in_pipeline: req.in_progress,
            days_left: req.days_left,
          })),
          branches: board.branches
            .filter((branch) => branch.gap > 0)
            .sort((a, b) => b.gap - a.gap)
            .slice(0, 15)
            .map((branch) => ({
              branch: branch.name,
              city: branch.city,
              gap: branch.gap,
              in_pipeline: branch.in_progress,
              free_interview_seats: branch.free_seats,
              cells_with_nobody: board.cells.filter((cell) => cell.branch_id === branch.id && cell.risk === "empty")
                .length,
            })),
        }}
      />
      <nav aria-label={t("view")}>
        <ul className="inline-flex items-center gap-1 rounded-control bg-surface-2 p-1 text-sm">
          {views.map((view) => (
            <li key={view.href}>
              <AppLink
                href={view.href}
                aria-current={view.active ? "true" : undefined}
                className={cn(
                  "inline-flex h-7 items-center rounded-chip px-2.5 font-medium transition-colors",
                  view.active ? "bg-surface text-fg shadow-[var(--elev-card)]" : "text-muted hover:text-fg",
                )}
              >
                {view.label}
              </AppLink>
            </li>
          ))}
        </ul>
      </nav>
      {board.cells.length === 0 ? (
        <Card>
          <EmptyState
            art="plane"
            product={BRAND_ID}
            locale={f.locale}
            title={short ? t("noneShort") : t("emptyTitle")}
            description={short ? t("noneShortBody") : t("emptyBody")}
            actions={
              <Button asChild>
                <AppLink href="/requisitions/new">
                  <Plus aria-hidden /> {t("emptyAction")}
                </AppLink>
              </Button>
            }
          />
        </Card>
      ) : (
        <StaffingMatrix board={board} />
      )}
      <Card>
        <CardHeader>
          <CardTitle>
            <Palette aria-hidden className="me-2 inline-block size-4 shrink-0 align-[-0.15em] text-muted" />
            {t("legend")}
          </CardTitle>
          <p className="text-sm text-muted">{t("legendHint")}</p>
        </CardHeader>
        <CardContent>
          <RiskLegend />
        </CardContent>
      </Card>
    </div>
  );
}

export default async function StaffingPage({ params, searchParams }: Props) {
  const { locale } = await params;
  setRequestLocale(locale);
  const t = await getTranslations("staffing");
  return (
    <>
      <PanelHeader compact initial={0} review="staffing">
        <PageHeader title={t("title")} description={t("description")} />
      </PanelHeader>
      <Suspense fallback={<SkeletonTable rows={5} columns={4} label={t("loading")} />}>
        <Board searchParams={searchParams} />
      </Suspense>
    </>
  );
}
