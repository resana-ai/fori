import { Building2, Gauge } from "lucide-react";

import { PanelHeader } from "@/components/hiring-scene";
import { Card, CardContent, CardHeader, CardTitle } from "@resana/ui/card";
import { crumbLink } from "@/components/app-link";
import { PageHeader } from "@resana/ui/page-header";
import { SkeletonCards } from "@resana/ui/skeleton";
import { CapacityEditor } from "@/components/capacity-editor";
import { getLocale, getTranslations, setRequestLocale } from "next-intl/server";
import { Suspense } from "react";
import { Status } from "@/components/status";
import { api } from "@/lib/api/client";
import { unwrap } from "@/lib/api/server";
import { formatter } from "@/lib/format";

type Props = { params: Promise<{ locale: string; id: string }> };

export async function generateMetadata({ params }: Props) {
  const { locale } = await params;
  const t = await getTranslations({ locale, namespace: "branches" });
  return { title: t("detail") };
}

async function Branch({ id }: { id: string }) {
  const t = await getTranslations("branches");
  const f = formatter(await getLocale());
  const client = await api();
  const branch = unwrap(await client.GET("/v1/branches/{branch_id}", { params: { path: { branch_id: id } } }));
  const capacity = unwrap(
    await client.GET("/v1/branches/{branch_id}/capacity-templates", { params: { path: { branch_id: id } } }),
  );
  return (
    <>
      <PanelHeader compact initial={0} review="fori_branch" subject={branch.id}>
        <PageHeader
          title={t("detail")}
          renderLink={crumbLink}
          breadcrumbs={[{ label: t("title"), href: "/branches" }]}
        />
      </PanelHeader>
      <div className="grid gap-6 lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)] lg:items-start">
        <Card className="min-w-0">
          <CardHeader>
            <CardTitle icon={<Building2 aria-hidden />}>
              <span className="flex flex-wrap items-center gap-x-3 gap-y-1">
                <bdi className="break-words [overflow-wrap:anywhere]">{branch.name}</bdi>{" "}
                <Status value={branch.status} />
              </span>
            </CardTitle>
          </CardHeader>
          <CardContent className="flex flex-col gap-2 text-sm">
            {branch.address_text && <p className="break-words">{branch.address_text}</p>}
            <dl className="grid gap-3 pt-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <dt className="text-muted">{t("code")}</dt>
                <dd className="num-latin break-all" dir="ltr">
                  {branch.code}
                </dd>
              </div>
              <div className="grid min-w-0 gap-1">
                <dt className="text-muted">{t("qr")}</dt>
                <dd className="num-latin w-full break-all" dir="ltr">
                  /b/{branch.public_code}
                </dd>
              </div>
              <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line pt-3">
                <dt className="text-muted">{t("managers")}</dt>
                <dd>{f.number(branch.managers.length)}</dd>
              </div>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <dt className="text-muted">{t("leads")}</dt>
                <dd>{f.number(branch.shift_leads.length)}</dd>
              </div>
            </dl>
          </CardContent>
        </Card>
        <Card className="min-w-0">
          <CardHeader>
            <CardTitle icon={<Gauge aria-hidden />}>{t("capacity")}</CardTitle>
          </CardHeader>
          <CardContent>
            <CapacityEditor key={branch.id} branch={branch.id} version={branch.version} plan={capacity} />
          </CardContent>
        </Card>
      </div>
    </>
  );
}

export default async function BranchPage({ params }: Props) {
  const { locale, id } = await params;
  setRequestLocale(locale);
  const t = await getTranslations("branches");
  return (
    <>
      <Suspense fallback={<SkeletonCards count={2} label={t("loading")} />}>
        <Branch id={id} />
      </Suspense>
    </>
  );
}
