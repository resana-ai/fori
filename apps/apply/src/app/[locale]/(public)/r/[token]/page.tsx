import { PageTitle } from "@resana/ui/page-art";
import { Alert } from "@resana/ui/alert";
import { Button } from "@resana/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@resana/ui/card";
import { Check, X } from "lucide-react";
import { getLocale, getTranslations, setRequestLocale } from "next-intl/server";
import { Expired, TokenFields } from "@/components/expired";
import { Notice, param } from "@/components/notice";
import { api, problemCode } from "@/lib/api/client";
import { formatter } from "@/lib/format";
import { answerReplacement } from "../../actions";

type Props = {
  params: Promise<{ locale: string; token: string }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
};

export async function generateMetadata({ params }: Props) {
  const { locale } = await params;
  const t = await getTranslations({ locale, namespace: "replacement" });
  return { title: t("title"), robots: { index: false } };
}

/** A seat that is free again: where, which shift, from when, the pay; the first yes takes it. */
export default async function ReplacementPage({ params, searchParams }: Props) {
  const { locale, token } = await params;
  setRequestLocale(locale);
  const t = await getTranslations("replacement");
  const f = formatter(await getLocale());
  const query = await searchParams;
  const { data: seat, error } = await (
    await api()
  ).GET("/v1/public/replacements/{token}", { params: { path: { token } } });
  if (!seat) return <Expired code={problemCode(error)} />;
  const rows: [string, string][] = [
    [t("branch"), seat.branch.name],
    [t("address"), seat.branch.address],
    [t("shift"), seat.shift_label],
    [t("pay"), seat.pay_display],
    [t("start"), seat.start_display],
  ];
  return (
    <section className="flex flex-col gap-4">
      <PageTitle className="text-xl font-bold" device="path">
        {t("heading", { role: seat.role_title })}
      </PageTitle>
      <Notice error={param(query, "error")} />
      {seat.state !== "open" ? (
        <Alert tone={seat.state === "yes" ? "success" : "info"} role="status">
          {t(`state.${seat.state}`)}
        </Alert>
      ) : null}
      <Card tone="flow">
        <CardHeader>
          <CardTitle className="text-base">{seat.role_title}</CardTitle>
        </CardHeader>
        <CardContent>
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 text-sm">
            {rows
              .filter(([, value]) => value)
              .map(([label, value]) => (
                <div key={label} className="contents">
                  <dt className="text-muted">{label}</dt>
                  <dd className="font-medium">{value}</dd>
                </div>
              ))}
          </dl>
        </CardContent>
      </Card>
      {seat.state === "open" ? (
        <>
          <p className="text-sm text-muted">{t("firstYes", { when: f.dateTime(seat.expires_at) })}</p>
          <form action={answerReplacement}>
            <TokenFields token={token} />
            <input type="hidden" name="answer" value="yes" />
            <Button type="submit" size="lg" block>
              <Check aria-hidden />
              {t("yes")}
            </Button>
          </form>
          <form action={answerReplacement}>
            <TokenFields token={token} />
            <input type="hidden" name="answer" value="no" />
            <Button type="submit" variant="outline" size="lg" block>
              <X aria-hidden />
              {t("no")}
            </Button>
          </form>
          <p className="text-sm text-muted">{t("noHarm")}</p>
        </>
      ) : null}
    </section>
  );
}
