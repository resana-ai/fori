import { Filter } from "lucide-react";

import { PanelHeader } from "@/components/hiring-scene";
import { Card, CardContent, CardHeader, CardTitle } from "@resana/ui/card";
import { PageHeader } from "@resana/ui/page-header";
import { SkeletonCards } from "@resana/ui/skeleton";
import { Stat } from "@resana/ui/stat";
import { getLocale, getTranslations, setRequestLocale } from "next-intl/server";
import { Suspense } from "react";
import { PageExplain } from "@/components/page-ai";
import { api } from "@/lib/api/client";
import { unwrap } from "@/lib/api/server";
import { formatter } from "@/lib/format";

type Props = { params: Promise<{ locale: string }> };

const STAGES = [
  "views",
  "apply_started",
  "applied",
  "eligible",
  "booked",
  "attended",
  "offered",
  "accepted",
  "started",
] as const;

interface Funnel {
  stages: Record<(typeof STAGES)[number], number>;
  median_time_to_hire_days: number | null;
}

export async function generateMetadata({ params }: Props) {
  const { locale } = await params;
  const t = await getTranslations({ locale, namespace: "reports" });
  return { title: t("title") };
}

async function Reports() {
  const t = await getTranslations("reports");
  const f = formatter(await getLocale());
  const client = await api();
  const funnel = unwrap(await client.GET("/v1/reports/funnel")) as unknown as Funnel;
  const attendance = unwrap(await client.GET("/v1/reports/no-show")) as unknown as {
    attendance_rate: number | null;
    bookings: number;
  };
  const top = Math.max(1, ...STAGES.map((s) => funnel.stages[s]));
  return (
    <div className="flex flex-col gap-6">
      <PageExplain
        locale={f.locale}
        surface="reports.funnel"
        title={t("title")}
        instruction="Explain this frontline hiring funnel: where applicants drop out and what the attendance rate means. Counts only."
        context={{
          stages: funnel.stages,
          median_days_to_hire: funnel.median_time_to_hire_days,
          interview_attendance_rate: attendance.attendance_rate,
          interview_bookings: attendance.bookings,
        }}
      />
      <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
        <Stat label={t("applied")} value={f.number(funnel.stages.applied)} />
        <Stat label={t("accepted")} value={f.number(funnel.stages.accepted)} />
        <Stat label={t("attendance")} value={f.percent(attendance.attendance_rate)} />
        <Stat
          label={t("timeToHire")}
          value={funnel.median_time_to_hire_days == null ? "—" : f.number(funnel.median_time_to_hire_days)}
          unit={t("days")}
        />
      </div>
      <Card>
        <CardHeader>
          <CardTitle>
            <Filter aria-hidden className="me-2 inline-block size-4 shrink-0 align-[-0.15em] text-muted" />
            {t("funnel")}
          </CardTitle>
        </CardHeader>
        <CardContent>
          <ul className="flex flex-col gap-3">
            {STAGES.map((stage) => (
              <li key={stage} className="grid grid-cols-[10rem_1fr_4rem] items-center gap-3 text-sm">
                <span>{t(`stages.${stage}`)}</span>
                <div aria-hidden className="h-2.5 overflow-hidden rounded-full bg-surface-2">
                  <div
                    className="h-full rounded-full bg-product"
                    style={{ width: `${(100 * funnel.stages[stage]) / top}%` }}
                  />
                </div>
                <span className="text-end">{f.number(funnel.stages[stage])}</span>
              </li>
            ))}
          </ul>
          <p className="mt-4 text-xs text-muted">{t("countsOnly")}</p>
        </CardContent>
      </Card>
    </div>
  );
}

export default async function ReportsPage({ params }: Props) {
  const { locale } = await params;
  setRequestLocale(locale);
  const t = await getTranslations("reports");
  return (
    <>
      <PanelHeader compact initial={2} review="pipeline_insights">
        <PageHeader title={t("title")} description={t("description")} />
      </PanelHeader>
      <Suspense fallback={<SkeletonCards count={2} label={t("loading")} />}>
        <Reports />
      </Suspense>
    </>
  );
}
