import { notFound } from "next/navigation";
import { PageHeader } from "@resana/ui/page-header";
import { getTranslations, setRequestLocale } from "next-intl/server";
import { CompanionSettings } from "@/components/companion-settings";
import { legacyCore } from "@/lib/copilot";
import { getMe } from "@/lib/session";

type Props = { params: Promise<{ locale: string }> };

export async function generateMetadata({ params }: Props) {
  const { locale } = await params;
  const t = await getTranslations({ locale, namespace: "companion" });
  return { title: t("title") };
}

/** Pair this browser with the company so the old Core's companion can post openings on boards. */
export default async function CompanionPage({ params }: Props) {
  const { locale } = await params;
  setRequestLocale(locale);
  if (!legacyCore()) notFound(); // Resana Core v2 has no browser companion
  const t = await getTranslations("companion");
  const me = await getMe();
  const admin = Boolean(me?.orgs?.some((org) => org.role === "owner" || org.role === "admin"));
  const coreUrl = (process.env.RESANA_CORE_PUBLIC_URL || process.env.OIDC_ISSUER || "").replace(/\/+$/, "");
  return (
    <>
      <PageHeader title={t("title")} description={t("body")} />
      <CompanionSettings coreUrl={coreUrl} manager={admin} />
    </>
  );
}
