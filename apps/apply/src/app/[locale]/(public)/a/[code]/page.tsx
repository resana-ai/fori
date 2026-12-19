import { notFound, redirect } from "next/navigation";
import { setRequestLocale } from "next-intl/server";
import { api } from "@/lib/api/client";
import { localePath } from "@/lib/paths";

type Props = { params: Promise<{ locale: string; code: string }> };

/** A poster, channel or referral code → its ad, keeping the code so the source is counted. */
export default async function TrackingPage({ params }: Props) {
  const { locale, code } = await params;
  setRequestLocale(locale);
  const { data } = await (await api()).GET("/v1/public/tracking/{code}", { params: { path: { code } } });
  const slug = (data as { slug?: string } | undefined)?.slug;
  if (!slug) notFound();
  redirect(localePath(locale, `/j/${slug}`, { t: code }));
}
