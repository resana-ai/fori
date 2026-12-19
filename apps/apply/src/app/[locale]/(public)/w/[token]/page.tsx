import { PageTitle } from "@resana/ui/page-art";
import { Alert } from "@resana/ui/alert";
import { Button } from "@resana/ui/button";
import { Card, CardContent } from "@resana/ui/card";
import { Check, X } from "lucide-react";
import { getTranslations, setRequestLocale } from "next-intl/server";
import { Expired, TokenFields } from "@/components/expired";
import { Notice, param } from "@/components/notice";
import { answerWaitlist } from "../../actions";

type Props = {
  params: Promise<{ locale: string; token: string }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
};

export async function generateMetadata({ params }: Props) {
  const { locale } = await params;
  const t = await getTranslations({ locale, namespace: "waitlist" });
  return { title: t("title"), robots: { index: false } };
}

/** A freed seat held for this person for 30 minutes: take it, or pass and stay in line. */
export default async function WaitlistPage({ params, searchParams }: Props) {
  const { locale, token } = await params;
  setRequestLocale(locale);
  const t = await getTranslations("waitlist");
  const query = await searchParams;
  const done = param(query, "done");
  const error = param(query, "error");
  if (error === "hold_expired" || error === "token_invalid") return <Expired code={error} />;
  return (
    <section className="flex flex-col gap-4">
      <PageTitle className="text-xl font-bold" device="meeting">
        {t("title")}
      </PageTitle>
      <Notice error={error} />
      {done ? (
        <Alert tone="success" role="status">
          {t(done === "accepted" ? "accepted" : "declined")}
        </Alert>
      ) : (
        <Card tone="flow">
          <CardContent className="flex flex-col gap-3 pt-6">
            <p>{t("body")}</p>
            <form action={answerWaitlist}>
              <TokenFields token={token} />
              <input type="hidden" name="answer" value="accept" />
              <Button type="submit" size="lg" block>
                <Check aria-hidden />
                {t("accept")}
              </Button>
            </form>
            <form action={answerWaitlist}>
              <TokenFields token={token} />
              <input type="hidden" name="answer" value="decline" />
              <Button type="submit" variant="ghost" block>
                <X aria-hidden />
                {t("decline")}
              </Button>
            </form>
          </CardContent>
        </Card>
      )}
    </section>
  );
}
