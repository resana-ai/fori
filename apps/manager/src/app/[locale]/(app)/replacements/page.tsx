import { Badge } from "@resana/ui/badge";
import { Button } from "@resana/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@resana/ui/card";
import { EmptyState } from "@resana/ui/empty-state";
import { PageHeader } from "@resana/ui/page-header";
import { SkeletonCards } from "@resana/ui/skeleton";
import { Play } from "lucide-react";
import { getLocale, getTranslations, setRequestLocale } from "next-intl/server";
import { Suspense } from "react";
import { AppLink } from "@/components/app-link";
import { PanelHeader } from "@/components/hiring-scene";
import { Status } from "@/components/status";
import { api } from "@/lib/api/client";
import { unwrap } from "@/lib/api/server";
import { BRAND_ID } from "@/lib/constants";
import { formatter } from "@/lib/format";
import type { StaffingBoard } from "@/lib/staffing";
import { type Seat, StartForm } from "./start-form";

type Props = { params: Promise<{ locale: string }> };

export async function generateMetadata({ params }: Props) {
  const { locale } = await params;
  const t = await getTranslations({ locale, namespace: "replacements" });
  return { title: t("title") };
}

/** Every seat still missing, once per shift of its requisition. */
async function missingSeats(): Promise<{ seats: Seat[]; tomorrow: string }> {
  const client = await api();
  const board = (await client.GET("/v1/staffing", { params: { query: { only_short: true } } })).data as unknown as
    StaffingBoard | undefined;
  if (!board) return { seats: [], tomorrow: "" };
  const day = new Date(`${board.today}T12:00:00Z`);
  day.setUTCDate(day.getUTCDate() + 1);
  const branches = new Map(board.branches.map((branch) => [branch.id, branch.name]));
  const wanted = [...new Set(board.cells.filter((cell) => cell.gap > 0).map((cell) => cell.requisition_id))].slice(
    0,
    12,
  );
  const requisitions = await Promise.all(
    wanted.map((id) => client.GET("/v1/requisitions/{requisition_id}", { params: { path: { requisition_id: id } } })),
  );
  const seats = requisitions.flatMap(({ data }) =>
    data
      ? board.cells
          .filter((cell) => cell.requisition_id === data.id && cell.gap > 0)
          .flatMap((cell) =>
            data.shifts.map((shift) => ({
              value: `${cell.opening_id}|${String(shift.key)}`,
              label: `${branches.get(cell.branch_id) ?? ""} · ${data.title} · ${String(shift.name)}`,
            })),
          )
      : [],
  );
  return { seats, tomorrow: day.toISOString().slice(0, 10) };
}

async function Replacements() {
  const t = await getTranslations("replacements");
  const f = formatter(await getLocale());
  const [rows, { seats, tomorrow }] = await Promise.all([
    (async () => unwrap(await (await api()).GET("/v1/replacements", { params: { query: {} } })))(),
    missingSeats(),
  ]);
  const active = rows.filter((row) => row.status !== "closed");
  const closed = rows.filter((row) => row.status === "closed");
  return (
    <div className="flex flex-col gap-6">
      {active.length === 0 ? (
        <Card>
          <EmptyState
            art="people"
            product={BRAND_ID}
            locale={f.locale}
            title={t("empty")}
            description={t("emptyBody")}
          />
        </Card>
      ) : (
        <ul className="grid gap-4 lg:grid-cols-2">
          {[...active, ...closed].map((row) => (
            <li key={row.id}>
              <Card className="h-full">
                <CardHeader>
                  <CardTitle className="flex flex-wrap items-center gap-2">
                    <bdi>{row.role_title}</bdi>
                    <Status value={row.status} />
                  </CardTitle>
                  <p className="text-sm text-muted">
                    <bdi>{row.branch.name}</bdi> · {row.shift_label}
                  </p>
                </CardHeader>
                <CardContent className="flex flex-col gap-3 text-sm">
                  <div className="flex flex-wrap gap-2">
                    <Badge tone="neutral">{t(`reasons.${row.reason}`)}</Badge>
                    <Badge tone="info">{t("startsOn", { date: f.date(row.start_date) })}</Badge>
                    <Badge tone="neutral">{t("askedCount", { count: row.asked, no: row.said_no })}</Badge>
                  </div>
                  <Button asChild variant="outline" size="sm" className="self-start">
                    <AppLink href={`/replacements/${row.id}`}>{t(row.status === "open" ? "choose" : "open")}</AppLink>
                  </Button>
                </CardContent>
              </Card>
            </li>
          ))}
        </ul>
      )}
      {seats.length > 0 ? (
        <Card>
          <CardHeader>
            <CardTitle>
              <Play aria-hidden className="me-2 inline-block size-4 shrink-0 align-[-0.15em] text-muted" />
              {t("startTitle")}
            </CardTitle>
            <p className="text-sm text-muted">{t("startBody")}</p>
          </CardHeader>
          <CardContent>
            <StartForm seats={seats} tomorrow={tomorrow} />
          </CardContent>
        </Card>
      ) : null}
    </div>
  );
}

export default async function ReplacementsPage({ params }: Props) {
  const { locale } = await params;
  setRequestLocale(locale);
  const t = await getTranslations("replacements");
  return (
    <>
      <PanelHeader compact initial={2}>
        <PageHeader title={t("title")} description={t("description")} />
      </PanelHeader>
      <Suspense fallback={<SkeletonCards count={2} label={t("loading")} />}>
        <Replacements />
      </Suspense>
    </>
  );
}
