import { Button } from "@resana/ui/button";
import { ClipboardList } from "lucide-react";
import { ResultBar } from "@/components/result-bar";
import { PanelHeader } from "@/components/hiring-scene";
import { filterKeys, chosen } from "@/lib/application-filters";
import { branchById, findBranches, findRequisitions, requisitionById } from "@/lib/pickers";
import { WorkPlan } from "@/components/work-plan";
import { shiftPlan } from "@/lib/work-plan";
import { Card } from "@resana/ui/card";
import { EmptyState } from "@resana/ui/empty-state";
import { PageHeader } from "@resana/ui/page-header";
import { SkeletonCards } from "@resana/ui/skeleton";
import { Table, TBody, TD, TH, THead, TR } from "@resana/ui/table";
import { getLocale, getNow, getTranslations, setRequestLocale } from "next-intl/server";
import { Suspense } from "react";
import { SavedViews } from "./saved-views";
import { AppLink } from "@/components/app-link";
import { FilterBar } from "@/components/filter-bar";
import { DirectoryRecovery, Pager, param } from "@/components/pager";
import { Status } from "@/components/status";
import { api } from "@/lib/api/client";
import { unwrap } from "@/lib/api/server";
import { BRAND_ID } from "@/lib/constants";
import { bookingTime, formatter } from "@/lib/format";

type Search = Record<string, string | string[] | undefined>;
type Props = {
  params: Promise<{ locale: string }>;
  searchParams: Promise<Search>;
};

const STATUSES = [
  "eligible",
  "needs_review",
  "waitlisted",
  "booked",
  "interviewed",
  "trial",
  "on_hold",
  "offered",
  "hired",
  "not_eligible",
  "rejected",
  "withdrawn",
];

export async function generateMetadata({ params }: Props) {
  const { locale } = await params;
  const t = await getTranslations({ locale, namespace: "applications" });
  return { title: t("title") };
}

async function Applications({ search }: { search: Promise<Search> }) {
  const query = await search;
  const t = await getTranslations("applications");
  const s = await getTranslations("status");
  const f = formatter(await getLocale());
  const fa = f.locale === "fa";
  const selected = Object.fromEntries(filterKeys.map((k) => [k, param(query, k)]));
  const filtered = filterKeys.some((k) => k !== "sort" && selected[k]);
  const [branch, role] = await Promise.all([
    selected.branch_id ? branchById(selected.branch_id) : null,
    selected.requisition_id ? requisitionById(selected.requisition_id) : null,
  ]);
  const response = await (
    await api()
  ).GET("/v1/applications", {
    params: {
      query: {
        status: param(query, "status"),
        q: param(query, "q"),
        branch_id: selected.branch_id,
        requisition_id: selected.requisition_id,
        sort: param(query, "sort") === "newest" ? "newest" : "order",
        cursor: param(query, "cursor"),
        limit: 25,
      },
    },
  });
  if (response.response.status === 422) {
    return <DirectoryRecovery path="/applications" params={query} fa={f.locale === "fa"} invalidFilters />;
  }
  if (param(query, "cursor") && (response.response.status === 400 || response.data?.items.length === 0)) {
    return <DirectoryRecovery path="/applications" params={query} fa={f.locale === "fa"} />;
  }
  const page = unwrap(response);
  return (
    <>
      <FilterBar
        search={t("search")}
        picks={[
          {
            name: "branch_id",
            label: fa ? "شعبه" : "Branch",
            placeholder: fa ? "همه‌ی شعبه‌ها" : "All branches",
            selected: chosen(selected.branch_id, branch, fa ? "شعبه انتخاب‌شده" : "Selected branch"),
            search: findBranches,
          },
          {
            name: "requisition_id",
            label: fa ? "درخواست نیرو" : "Staffing request",
            placeholder: fa ? "همه‌ی درخواست‌های نیرو" : "All staffing requests",
            selected: chosen(
              selected.requisition_id,
              role,
              fa ? "درخواست نیروی انتخاب‌شده" : "Selected staffing request",
            ),
            search: findRequisitions,
          },
        ]}
        selects={[
          {
            name: "status",
            label: t("allStatuses"),
            options: STATUSES.map((v) => ({ value: v, label: s(v) })),
          },
          {
            name: "sort",
            label: t("sortOrder"),
            options: [{ value: "newest", label: t("sortNewest") }],
          },
        ]}
      />
      <ResultBar path="/applications" params={query} total={page.total} fa={fa} />
      <Suspense fallback={null}>
        <SavedViews filters={selected} />
      </Suspense>
      <WorkPlan
        key={JSON.stringify(query)}
        heading={["Branch follow-ups", "پیگیری درخواست‌های شعبه"]}
        context={[
          "This page only. Interview starts within 24 hours, decisions, review flags and applications waiting three days come first.",
          "فقط همین صفحه. مصاحبه‌های نزدیک، پرونده‌های منتظر تصمیم یا بررسی و درخواست‌های سه روزه در اولویت‌اند.",
        ]}
        persian={f.locale === "fa"}
        items={shiftPlan(page.items, (await getNow()).getTime())}
      />
      {page.items.length === 0 ? (
        <Card>
          <EmptyState
            art="people"
            product={BRAND_ID}
            locale={f.locale}
            title={filtered ? (fa ? "درخواستی با این فیلترها پیدا نشد" : "No applications match") : t("empty")}
            description={
              filtered
                ? fa
                  ? "فیلتر شعبه یا درخواست نیرو را بردارید."
                  : "Clear the branch or role selection and try again."
                : t("emptyBody")
            }
            actions={
              <Button asChild>
                <AppLink href="/requisitions">
                  <ClipboardList aria-hidden /> {t("emptyAction")}
                </AppLink>
              </Button>
            }
          />
        </Card>
      ) : (
        <Card>
          <Table aria-label={t("title")}>
            <THead>
              <TR>
                <TH>{t("name")}</TH>
                <TH>{t("phone")}</TH>
                <TH>{t("requisition")}</TH>
                <TH>{t("branches")}</TH>
                <TH>{t("status")}</TH>
                <TH>{t("booking")}</TH>
                <TH>{t("applied")}</TH>
              </TR>
            </THead>
            <TBody>
              {page.items.map((item) => (
                <TR key={item.id}>
                  <TD mobileLabel={t("name")}>
                    <AppLink
                      href={`/applications/${item.id}`}
                      className="inline-flex items-center font-medium hover:underline max-sm:min-h-11"
                    >
                      {item.first_name || "—"}
                    </AppLink>
                  </TD>
                  <TD mobileLabel={t("phone")}>
                    <bdi dir="ltr">{f.digits(item.phone_masked)}</bdi>
                  </TD>
                  <TD mobileLabel={t("requisition")}>{item.title}</TD>
                  <TD mobileLabel={t("branches")}>{f.list(item.branch_prefs.map((b) => b.name))}</TD>
                  <TD mobileLabel={t("status")}>
                    <Status value={item.status} />
                  </TD>
                  <TD mobileLabel={t("booking")}>{item.booking ? bookingTime(item.booking, f) : "—"}</TD>
                  <TD mobileLabel={t("applied")}>{f.date(item.applied_at)}</TD>
                </TR>
              ))}
            </TBody>
          </Table>
        </Card>
      )}
      <Pager path="/applications" params={query} next={page.next_cursor} />
    </>
  );
}

export default async function ApplicationsPage({ params, searchParams }: Props) {
  const { locale } = await params;
  setRequestLocale(locale);
  const t = await getTranslations("applications");
  return (
    <>
      <PanelHeader initial={1} review="pipeline_insights">
        <PageHeader title={t("title")} description={t("description")} />
      </PanelHeader>
      <Suspense fallback={<SkeletonCards count={3} label={t("loading")} />}>
        <Applications search={searchParams} />
      </Suspense>
    </>
  );
}
