import { PageTitle } from "@resana/ui/page-art";
import { Alert } from "@resana/ui/alert";
import { Button } from "@resana/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@resana/ui/card";
import { Field } from "@resana/ui/field";
import { Textarea } from "@resana/ui/input";
import { Check, X } from "lucide-react";
import { getLocale, getTranslations, setRequestLocale } from "next-intl/server";
import { DeviceCheck } from "@/components/device-check";
import { Expired, TokenFields } from "@/components/expired";
import { Notice, param } from "@/components/notice";
import { api, problemCode } from "@/lib/api/client";
import { formatter } from "@/lib/format";
import type { OfferView } from "@/lib/types";
import { answerOffer } from "../../actions";

type Props = {
  params: Promise<{ locale: string; token: string }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
};

export async function generateMetadata({ params }: Props) {
  const { locale } = await params;
  const t = await getTranslations({ locale, namespace: "offer" });
  return { title: t("title"), robots: { index: false } };
}

/** The job offer: what, where, when, pay — accept with one tap, or decline with a reason. */
export default async function OfferPage({ params, searchParams }: Props) {
  const { locale, token } = await params;
  setRequestLocale(locale);
  const t = await getTranslations("offer");
  const f = formatter(await getLocale());
  const query = await searchParams;
  const { data, error } = await (await api()).GET("/v1/public/offers/{token}", { params: { path: { token } } });
  if (!data) {
    if (problemCode(error) === "device_verification_required") {
      return (
        <>
          <Notice error={param(query, "error")} />
          <DeviceCheck error={error} token={token} back={`/o/${token}`} step={param(query, "step")} />
        </>
      );
    }
    return <Expired code={problemCode(error)} />;
  }
  const offer = data as unknown as OfferView;
  const done = param(query, "done");
  const rows: [string, string][] = [
    [t("branch"), offer.branch.name],
    [t("shift"), offer.shift_label],
    [t("pay"), offer.pay.display],
    [
      t("contract"),
      t.has(`contracts.${offer.contract_type}`) ? t(`contracts.${offer.contract_type}`) : offer.contract_type,
    ],
    [t("start"), offer.start_display],
  ];
  return (
    <section className="flex flex-col gap-4">
      <PageTitle className="text-xl font-bold" device="review">
        {t("heading", { role: offer.role_title })}
      </PageTitle>
      <Notice notice={param(query, "notice")} error={param(query, "error")} />
      {done ? (
        <Alert tone="success" role="status">
          {t(done === "accepted" ? "accepted" : "declined")}
        </Alert>
      ) : null}
      <Card tone="flow">
        <CardHeader>
          <CardTitle className="text-base">{offer.role_title}</CardTitle>
        </CardHeader>
        <CardContent>
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 text-sm">
            {rows.map(([label, value]) => (
              <div key={label} className="contents">
                <dt className="text-muted">{label}</dt>
                <dd className="font-medium">{value}</dd>
              </div>
            ))}
          </dl>
          {offer.pay.insurance ? <p className="pt-3 text-sm">{t("insurance")}</p> : null}
        </CardContent>
      </Card>
      {offer.status === "sent" && !done ? (
        <>
          {offer.expires_at ? (
            <p className="text-sm text-muted">{t("expires", { when: f.dateTime(offer.expires_at) })}</p>
          ) : null}
          <form action={answerOffer}>
            <TokenFields token={token} />
            <input type="hidden" name="answer" value="accept" />
            <Button type="submit" size="lg" block>
              <Check aria-hidden />
              {t("accept")}
            </Button>
          </form>
          <details className="text-sm">
            <summary className="cursor-pointer text-muted">{t("decline")}</summary>
            <form action={answerOffer} className="mt-3 flex flex-col gap-3">
              <TokenFields token={token} />
              <input type="hidden" name="answer" value="decline" />
              <Field label={t("reason")} optional>
                <Textarea name="reason" maxLength={500} rows={2} />
              </Field>
              <Button type="submit" variant="outline">
                <X aria-hidden />
                {t("confirmDecline")}
              </Button>
            </form>
          </details>
        </>
      ) : !done ? (
        <p className="text-sm font-medium">
          {t.has(`state.${offer.status}`) ? t(`state.${offer.status}`) : offer.status}
        </p>
      ) : null}
    </section>
  );
}
