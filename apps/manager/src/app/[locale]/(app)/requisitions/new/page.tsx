import { crumbLink } from "@/components/app-link";
import { PageHeader } from "@resana/ui/page-header";
import { SkeletonCards } from "@resana/ui/skeleton";
import { getTranslations, setRequestLocale } from "next-intl/server";
import { Suspense } from "react";
import { api } from "@/lib/api/client";
import { findActiveBranches } from "@/lib/pickers";
import { RequisitionForm } from "../requisition-form";

type Props = { params: Promise<{ locale: string }> };

export async function generateMetadata({ params }: Props) {
  const { locale } = await params;
  const t = await getTranslations({ locale, namespace: "requisitions.form" });
  return { title: t("title") };
}

async function Form() {
  const client = await api();
  const [branches, channels] = await Promise.all([
    findActiveBranches(""),
    client.GET("/v1/channels").then((result) => result.data ?? []),
  ]);
  return (
    <RequisitionForm
      branches={branches.items.map((b) => ({ id: b.id, name: b.label }))}
      total={branches.total ?? undefined}
      channels={channels.filter((c) => c.available).map((c) => ({ channel: c.channel, name: c.name, mode: c.mode }))}
    />
  );
}

export default async function NewRequisitionPage({ params }: Props) {
  const { locale } = await params;
  setRequestLocale(locale);
  const t = await getTranslations("requisitions");
  return (
    <>
      <PageHeader
        title={t("form.title")}
        renderLink={crumbLink}
        breadcrumbs={[{ label: t("title"), href: "/requisitions" }]}
      />
      <Suspense fallback={<SkeletonCards count={3} label={t("loading")} />}>
        <Form />
      </Suspense>
    </>
  );
}
