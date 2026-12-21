import { PanelHeader } from "@/components/hiring-scene";
import { ShiftQueue } from "./queue";
import { Card } from "@resana/ui/card";
import { EmptyState } from "@resana/ui/empty-state";
import { PageHeader } from "@resana/ui/page-header";
import { SkeletonCards } from "@resana/ui/skeleton";
import { getLocale, getTranslations, setRequestLocale } from "next-intl/server";
import { Suspense } from "react";

import { api } from "@/lib/api/client";
import { unwrap } from "@/lib/api/server";
import { BRAND_ID } from "@/lib/constants";
import { formatter } from "@/lib/format";

type Props = { params: Promise<{ locale: string }> };

export async function generateMetadata({ params }: Props) {
  const { locale } = await params;
  const t = await getTranslations({ locale, namespace: "today" });
  return { title: t("title") };
}

async function Slots() {
  const t = await getTranslations("today");

  const f = formatter(await getLocale());
  const slots = unwrap(await (await api()).GET("/v1/slots"));
  if (slots.length === 0) {
    return (
      <Card>
        <EmptyState art="inbox" product={BRAND_ID} locale={f.locale} title={t("empty")} description={t("emptyBody")} />
      </Card>
    );
  }
  return <ShiftQueue slots={slots} />;
}

export default async function TodayPage({ params }: Props) {
  const { locale } = await params;
  setRequestLocale(locale);
  const t = await getTranslations("today");
  return (
    <>
      <PanelHeader compact initial={1} review="fori_branches">
        <PageHeader title={t("title")} description={t("description")} />
      </PanelHeader>
      <Suspense fallback={<SkeletonCards count={3} label={t("loading")} />}>
        <Slots />
      </Suspense>
    </>
  );
}
