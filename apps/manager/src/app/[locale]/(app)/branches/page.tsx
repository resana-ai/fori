import { ResultBar } from "@/components/result-bar";
import { copilotEndpoint } from "@/lib/copilot-launcher";
import { CopilotLauncher } from "@/components/copilot-launcher";
import { PanelHeader } from "@/components/hiring-scene";
import { Card } from "@resana/ui/card";
import { EmptyState } from "@resana/ui/empty-state";
import { PageHeader } from "@resana/ui/page-header";
import { SkeletonCards } from "@resana/ui/skeleton";
import { Table, TBody, TD, TH, THead, TR } from "@resana/ui/table";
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

export async function generateMetadata({ params }: Props) {
  const { locale } = await params;
  const t = await getTranslations({ locale, namespace: "branches" });
  return { title: t("title") };
}

async function Branches({ search }: { search: Promise<Search> }) {
  const query = await search;
  const t = await getTranslations("branches");
  const s = await getTranslations("status");
  const f = formatter(await getLocale());
  const response = await (
    await api()
  ).GET("/v1/branches", {
    params: {
      query: {
        q: param(query, "q"),
        status: param(query, "status") as "active" | "archived" | undefined,
        cursor: param(query, "cursor"),
        limit: 50,
      },
    },
  });
  if (response.response.status === 422) {
    return <DirectoryRecovery path="/branches" params={query} fa={f.locale === "fa"} invalidFilters />;
  }
  if (param(query, "cursor") && (response.response.status === 400 || response.data?.items.length === 0)) {
    return <DirectoryRecovery path="/branches" params={query} fa={f.locale === "fa"} />;
  }
  const page = unwrap(response);
  const base = copilotEndpoint(process.env.RESANA_HIRE_COPILOT_URL);
  const me = base
    ? await (
        await api()
      )
        .GET("/v1/me", { params: { query: { include_mcp: true } } })
        .then(({ data }) => data)
        .catch(() => null)
    : null;
  const org = me?.mcp_enabled ? me.orgs.find((o) => o.id === me.org_id)?.id : undefined;
  return (
    <>
      <CopilotLauncher
        base={base}
        org={org}
        persian={f.locale === "fa"}
        items={page.items
          .filter((b) => b.status === "active")
          .map((b) => ({ value: b.id, label: b.code + " · " + b.name }))}
      />
      <FilterBar
        search={t("search")}
        selects={[
          {
            name: "status",
            label: t("allStatuses"),
            options: ["active", "archived"].map((value) => ({ value, label: s(value) })),
          },
        ]}
      />
      <ResultBar path="/branches" params={query} total={page.total} fa={f.locale === "fa"} />
      {page.items.length === 0 ? (
        <Card>
          <EmptyState
            art="plane"
            product={BRAND_ID}
            locale={f.locale}
            title={t("empty")}
            description={param(query, "status") || param(query, "q") ? t("noMatch") : t("emptyBody")}
          />
        </Card>
      ) : (
        <Card>
          <Table aria-label={t("title")}>
            <THead>
              <TR>
                <TH>{t("code")}</TH>
                <TH>{t("name")}</TH>
                <TH>{t("district")}</TH>
                <TH>{t("managers")}</TH>
                <TH>{t("status")}</TH>
              </TR>
            </THead>
            <TBody>
              {page.items.map((b) => (
                <TR key={b.id}>
                  <TD mobileLabel={t("code")}>
                    <bdi className="num-latin" dir="ltr">
                      {b.code}
                    </bdi>
                  </TD>
                  <TD mobileLabel={t("name")}>
                    <AppLink
                      href={`/branches/${b.id}`}
                      className="inline-flex items-center font-medium hover:underline max-sm:min-h-11"
                    >
                      {b.name}
                    </AppLink>
                  </TD>
                  <TD mobileLabel={t("district")}>{f.list([b.city, b.district])}</TD>
                  <TD mobileLabel={t("managers")}>{f.number(b.managers.length)}</TD>
                  <TD mobileLabel={t("status")}>
                    <Status value={b.status} />
                  </TD>
                </TR>
              ))}
            </TBody>
          </Table>
        </Card>
      )}
      <Pager path="/branches" params={query} next={page.next_cursor} />
    </>
  );
}

export default async function BranchesPage({ params, searchParams }: Props) {
  const { locale } = await params;
  setRequestLocale(locale);
  const t = await getTranslations("branches");
  return (
    <>
      <PanelHeader initial={0}>
        <PageHeader title={t("title")} description={t("description")} />
      </PanelHeader>
      <Suspense fallback={<SkeletonCards count={2} label={t("loading")} />}>
        <Branches search={searchParams} />
      </Suspense>
    </>
  );
}
