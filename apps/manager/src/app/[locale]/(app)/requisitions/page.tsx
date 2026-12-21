import { ReadCooldown } from "@/components/read-cooldown";
import { ResultBar } from "@/components/result-bar";
import { PanelHeader } from "@/components/hiring-scene";
import { Button } from "@resana/ui/button";
import { Card } from "@resana/ui/card";
import { EmptyState } from "@resana/ui/empty-state";
import { PageHeader } from "@resana/ui/page-header";
import { SkeletonCards } from "@resana/ui/skeleton";
import { Table, TBody, TD, TH, THead, TR } from "@resana/ui/table";
import { Plus } from "lucide-react";
import { getLocale, getTranslations, setRequestLocale } from "next-intl/server";
import { Suspense } from "react";
import { AppLink } from "@/components/app-link";
import { FilterBar } from "@/components/filter-bar";
import { DirectoryRecovery, Pager, param } from "@/components/pager";
import { Status } from "@/components/status";
import { api } from "@/lib/api/client";
import { unwrap } from "@/lib/api/server";
import { BRAND_ID } from "@/lib/constants";
import { formatter } from "@/lib/format";

type Search = Record<string, string | string[] | undefined>;
type Props = { params: Promise<{ locale: string }>; searchParams: Promise<Search> };
type ReqStatus = "draft" | "open" | "paused" | "filled" | "closed";

export async function generateMetadata({ params }: Props) {
  const { locale } = await params;
  const t = await getTranslations({ locale, namespace: "requisitions" });
  return { title: t("title") };
}

async function Requisitions({ search }: { search: Promise<Search> }) {
  const query = await search;
  const t = await getTranslations("requisitions");
  const s = await getTranslations("status");
  const f = formatter(await getLocale());
  const response = await (
    await api()
  ).GET("/v1/requisitions", {
    params: {
      query: {
        status: param(query, "status") as ReqStatus | undefined,
        q: param(query, "q"),
        cursor: param(query, "cursor"),
      },
    },
  });
  if (response.response.status === 429) {
    return <ReadCooldown fa={f.locale === "fa"} retryAfter={response.response.headers.get("retry-after")} />;
  }
  if (response.response.status === 422) {
    return <DirectoryRecovery path="/requisitions" params={query} fa={f.locale === "fa"} invalidFilters />;
  }
  if (param(query, "cursor") && (response.response.status === 400 || response.data?.items.length === 0)) {
    return <DirectoryRecovery path="/requisitions" params={query} fa={f.locale === "fa"} />;
  }
  const page = unwrap(response);
  return (
    <>
      <FilterBar
        search={t("search")}
        selects={[
          {
            name: "status",
            label: t("allStatuses"),
            options: ["draft", "open", "paused", "filled", "closed"].map((v) => ({ value: v, label: s(v) })),
          },
        ]}
      />
      <ResultBar path="/requisitions" params={query} total={page.total} fa={f.locale === "fa"} />
      {page.items.length === 0 ? (
        <Card>
          <EmptyState
            art="plane"
            product={BRAND_ID}
            locale={f.locale}
            title={t("empty")}
            description={t("emptyBody")}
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
        <Card>
          <Table aria-label={t("title")}>
            <THead>
              <TR>
                <TH>{t("jobTitle")}</TH>
                <TH>{t("status")}</TH>
                <TH>{t("branches")}</TH>
                <TH>{t("filled")}</TH>
                <TH>{t("deadline")}</TH>
              </TR>
            </THead>
            <TBody>
              {page.items.map((r) => (
                <TR key={r.id}>
                  <TD mobileLabel={t("jobTitle")}>
                    <AppLink
                      href={`/requisitions/${r.id}`}
                      className="inline-flex items-center font-medium hover:underline max-sm:min-h-11"
                    >
                      {r.title}
                    </AppLink>
                  </TD>
                  <TD mobileLabel={t("status")}>
                    <Status value={r.status} />
                  </TD>
                  <TD mobileLabel={t("branches")}>{f.number(r.branches)}</TD>
                  <TD mobileLabel={t("filled")}>
                    {f.number(r.filled)} / {f.number(r.headcount)}
                  </TD>
                  <TD mobileLabel={t("deadline")}>{f.date(r.deadline)}</TD>
                </TR>
              ))}
            </TBody>
          </Table>
        </Card>
      )}
      <Pager path="/requisitions" params={query} next={page.next_cursor} />
    </>
  );
}

export default async function RequisitionsPage({ params, searchParams }: Props) {
  const { locale } = await params;
  setRequestLocale(locale);
  const t = await getTranslations("requisitions");
  return (
    <>
      <PanelHeader initial={0} review="fori_branches">
        <PageHeader
          title={t("title")}
          description={t("description")}
          actions={
            <div className="flex flex-wrap items-center gap-3">
              {process.env.RESANA_DISCOVERY_URL && (
                <a
                  href={process.env.RESANA_DISCOVERY_URL}
                  className="rounded-control px-3 py-2 text-sm font-medium underline-offset-4 hover:underline focus-visible:outline-2"
                >
                  {locale === "fa" ? "جست‌وجو در بازار کار" : "Explore the job market"}
                </a>
              )}
              <Button asChild>
                <AppLink href="/requisitions/new">
                  <Plus aria-hidden /> {t("new")}
                </AppLink>
              </Button>
            </div>
          }
        />
      </PanelHeader>
      <Suspense fallback={<SkeletonCards count={3} label={t("loading")} />}>
        <Requisitions search={searchParams} />
      </Suspense>
    </>
  );
}
