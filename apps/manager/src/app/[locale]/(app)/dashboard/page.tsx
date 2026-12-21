import { Button } from "@resana/ui/button";
import { Clock, Plus } from "lucide-react";

import { PanelHeader } from "@/components/hiring-scene";
import { Card, CardContent, CardHeader, CardTitle } from "@resana/ui/card";
import { EmptyState } from "@resana/ui/empty-state";
import { PageHeader } from "@resana/ui/page-header";
import { SkeletonCards } from "@resana/ui/skeleton";
import { Stat } from "@resana/ui/stat";
import { Table, TBody, TD, TH, THead, TR } from "@resana/ui/table";
import { getLocale, getTranslations, setRequestLocale } from "next-intl/server";
import { Suspense } from "react";
import { AppLink } from "@/components/app-link";
import { api } from "@/lib/api/client";
import { unwrap } from "@/lib/api/server";
import { BRAND_ID } from "@/lib/constants";
import { formatter } from "@/lib/format";
import { BriefingSkeleton, CopilotInsights } from "@/components/copilot-insights";

type Props = { params: Promise<{ locale: string }> };

interface Summary {
  open_requisitions: number;
  open_openings: number;
  overdue_tasks: number;
  pending_outcomes: number;
  offers_ready: number;
  slots: {
    id: string;
    branch_id: string;
    branch_name?: string | null;
    kind: string;
    starts_at: string;
    capacity: number;
    booked: number;
    confirmed: number;
    unconfirmed: number;
    call: number;
  }[];
}

export async function generateMetadata({ params }: Props) {
  const { locale } = await params;
  const t = await getTranslations({ locale, namespace: "dashboard" });
  return { title: t("title") };
}

async function Overview() {
  const t = await getTranslations("dashboard");
  const f = formatter(await getLocale());
  const data = unwrap(await (await api()).GET("/v1/dashboard/summary")) as unknown as Summary;
  const stats = [
    { label: t("openRequisitions"), value: data.open_requisitions, href: "/requisitions?status=open" },
    { label: t("openOpenings"), value: data.open_openings, href: "/requisitions" },
    { label: t("offersReady"), value: data.offers_ready, href: "/offers" },
    { label: t("pendingOutcomes"), value: data.pending_outcomes, href: "/applications?status=rejected" },
    { label: t("overdueTasks"), value: data.overdue_tasks, href: "/tasks" },
  ];
  // someone with one branch needs no branch column; headquarters sees whose interview each one is
  const severalBranches = new Set(data.slots.map((slot) => slot.branch_id)).size > 1;
  return (
    <div className="flex flex-col gap-6">
      <div className="grid grid-cols-2 gap-4 md:grid-cols-5">
        {stats.map((s) => (
          <AppLink key={s.label} href={s.href} className="rounded-xl focus-visible:outline-2">
            <Stat label={s.label} value={f.number(s.value)} className="h-full justify-between" />
          </AppLink>
        ))}
      </div>
      <Card>
        <CardHeader>
          <CardTitle>
            <Clock aria-hidden className="me-2 inline-block size-4 shrink-0 align-[-0.15em] text-muted" />
            {t("today")}
          </CardTitle>
        </CardHeader>
        <CardContent>
          {data.slots.length === 0 ? (
            <EmptyState
              art="inbox"
              product={BRAND_ID}
              locale={f.locale}
              title={t("todayEmpty")}
              description={t("todayEmptyBody")}
              actions={
                <Button asChild>
                  <AppLink href="/requisitions/new">
                    <Plus aria-hidden /> {t("todayEmptyAction")}
                  </AppLink>
                </Button>
              }
            />
          ) : (
            <Table>
              <THead>
                <TR>
                  <TH>{t("time")}</TH>
                  {severalBranches ? <TH>{t("branch")}</TH> : null}
                  <TH>{t("kind")}</TH>
                  <TH>{t("booked")}</TH>
                  <TH>{t("confirmed")}</TH>
                  <TH>{t("call")}</TH>
                </TR>
              </THead>
              <TBody>
                {data.slots.map((slot) => (
                  <TR key={slot.id}>
                    <TD>
                      <AppLink href={`/today/${slot.id}`} className="font-medium hover:underline">
                        {f.time(slot.starts_at)}
                      </AppLink>
                    </TD>
                    {severalBranches ? (
                      <TD>
                        <bdi>{slot.branch_name ?? "—"}</bdi>
                      </TD>
                    ) : null}
                    <TD>{t(`kinds.${slot.kind}`)}</TD>
                    <TD>
                      {f.number(slot.booked)} / {f.number(slot.capacity)}
                    </TD>
                    <TD>{f.number(slot.confirmed)}</TD>
                    <TD>{slot.call ? f.number(slot.call) : "—"}</TD>
                  </TR>
                ))}
              </TBody>
            </Table>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

export default async function DashboardPage({ params }: Props) {
  const { locale } = await params;
  setRequestLocale(locale);
  const t = await getTranslations("dashboard");
  return (
    <>
      <PanelHeader>
        <PageHeader title={t("title")} description={t("description")} />
      </PanelHeader>
      <Suspense fallback={<BriefingSkeleton />}>
        <CopilotInsights product="fori" locale={locale} />
      </Suspense>
      <Suspense fallback={<SkeletonCards count={4} label={t("loading")} />}>
        <Overview />
      </Suspense>
    </>
  );
}
