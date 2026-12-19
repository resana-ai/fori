import { PageTitle } from "@resana/ui/page-art";
import { Button } from "@resana/ui/button";
import { Card, CardContent } from "@resana/ui/card";
import { Field } from "@resana/ui/field";
import { Textarea } from "@resana/ui/input";
import { Send } from "lucide-react";
import { getTranslations, setRequestLocale } from "next-intl/server";
import { Notice, param } from "@/components/notice";
import { reportAd } from "../../../actions";

type Props = {
  params: Promise<{ locale: string; slug: string }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
};

const REASONS = ["asks_money", "fake_brand", "discrimination", "other"] as const;

export async function generateMetadata({ params }: Props) {
  const { locale } = await params;
  const t = await getTranslations({ locale, namespace: "report" });
  return { title: t("title"), robots: { index: false } };
}

/** «Report this ad»: Resana reviews it; asking applicants for money is never allowed. */
export default async function ReportPage({ params, searchParams }: Props) {
  const { locale, slug } = await params;
  setRequestLocale(locale);
  const t = await getTranslations("report");
  const query = await searchParams;
  return (
    <section className="flex flex-col gap-4">
      <PageTitle className="text-xl font-bold" device="shield">
        {t("title")}
      </PageTitle>
      <p className="text-sm text-muted">{t("body")}</p>
      <Notice error={param(query, "error")} />
      <Card>
        <CardContent className="pt-6">
          <form action={reportAd} className="flex flex-col gap-4">
            <input type="hidden" name="slug" value={slug} />
            <input type="hidden" name="_idem" value={crypto.randomUUID()} />
            <fieldset className="flex flex-col gap-2">
              <legend className="mb-1 text-sm font-medium">{t("reason")}</legend>
              {REASONS.map((reason) => (
                <label key={reason} className="flex items-center gap-3">
                  <input
                    type="radio"
                    name="reason"
                    value={reason}
                    required
                    className="size-5 accent-[var(--color-product)]"
                  />
                  <span>{t(`reasons.${reason}`)}</span>
                </label>
              ))}
            </fieldset>
            <Field label={t("details")} optional>
              <Textarea name="details" maxLength={1000} />
            </Field>
            <Button type="submit" size="lg">
              <Send aria-hidden />
              {t("send")}
            </Button>
          </form>
        </CardContent>
      </Card>
    </section>
  );
}
