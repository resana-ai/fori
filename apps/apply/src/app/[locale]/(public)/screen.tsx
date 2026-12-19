/** @jsxImportSource hono/jsx */
"use no memo";
import { PageTitle, Card, CardContent, CardHeader, CardTitle } from "@/mobile/parts";
import { getTranslations, setRequestLocale } from "next-intl/server";
import { Notice, param } from "@/mobile/notice";
import { PhoneSteps } from "@/mobile/phone-steps";

type Props = {
  params: Promise<{ locale: string }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
};

export default async function HomePage({ params, searchParams }: Props) {
  const { locale } = await params;
  setRequestLocale(locale);
  const t = await getTranslations("home");
  const query = await searchParams;
  const step = param(query, "step") === "code" ? "code" : "phone";
  return (
    <div className="flex flex-col gap-6">
      <section className="flex flex-col gap-3 pt-4">
        <PageTitle className="text-balance text-3xl font-bold" device="broadcast">
          {t("title")}
        </PageTitle>
        <p className="text-pretty text-muted">{t("subtitle")}</p>
        <ol className="flex flex-col gap-2 text-sm">
          {(["one", "two", "three"] as const).map((key, i) => (
            <li key={key} className="flex items-start gap-3">
              <span className="grid size-7 shrink-0 place-items-center rounded-full bg-product-soft font-bold text-product-fg">
                {t(`stepNumbers.${i}`)}
              </span>
              <span className="pt-1">{t(`steps.${key}`)}</span>
            </li>
          ))}
        </ol>
      </section>
      <Card id="link">
        <CardHeader>
          <CardTitle as="h2" className="text-base">
            {t("lostTitle")}
          </CardTitle>
          <p className="text-sm text-muted">{t("lostBody")}</p>
        </CardHeader>
        <CardContent>
          <Notice notice={param(query, "notice")} error={param(query, "error")} />
          <PhoneSteps step={step} back="/" purpose="portal" />
        </CardContent>
      </Card>
      <p className="text-center text-xs text-muted">{t("noMoney")}</p>
    </div>
  );
}
