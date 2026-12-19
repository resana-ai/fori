/** @jsxImportSource hono/jsx */
"use no memo";
import { PageTitle, Button, Card, CardContent, AppLink } from "@/mobile/parts";
import { Check } from "@/mobile/icons";
import { go } from "@/mobile/dispatch";
import { getTranslations, setRequestLocale } from "next-intl/server";
import { Expired, TokenFields } from "@/mobile/expired";
import { Notice, param } from "@/mobile/notice";
import { AgeField, QuestionFields } from "@/mobile/question-fields";
import { api, problemCode } from "@/lib/api/client";
import { localePath } from "@/lib/paths";
import type { Opening, Portal } from "@/lib/types";

type Props = {
  params: Promise<{ locale: string; token: string }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
};

/** "Fix my answer": once per application, the ad's questions with the answers as they stand. */
export default async function FixAnswersPage({ params, searchParams }: Props) {
  const { locale, token } = await params;
  setRequestLocale(locale);
  const t = await getTranslations("portal.fix");
  const query = await searchParams;
  const client = await api();
  const { data, error } = await client.GET("/v1/public/me/{token}", { params: { path: { token } } });
  if (!data) return <Expired code={problemCode(error)} />;
  const portal = data as unknown as Portal;
  const card = portal.applications.find((a) => a.application_id === portal.current_application_id);
  if (!card?.fix || !card.actions.fix_answers) go(localePath(locale, `/me/${token}`));
  const ad = await client.GET("/v1/public/openings/{slug}", { params: { path: { slug: card.fix.slug } } });
  const questions = (ad.data as unknown as Opening | undefined)?.questions;
  return (
    <section className="flex flex-col gap-4">
      <PageTitle className="text-xl font-bold" device="tools">
        {t("title")}
      </PageTitle>
      <p className="text-sm text-muted">{t("once")}</p>
      <Notice error={param(query, "error")} />
      <Card>
        <CardContent className="pt-6">
          {questions ? (
            <form method="post" className="flex flex-col gap-5">
              <input type="hidden" name="_op" value="fixAnswers" />
              <TokenFields token={token} />
              <AgeField initial={card.fix.answers.legal_age_band} />
              <QuestionFields
                questions={questions}
                values={{
                  branch_prefs: card.fix.branch_prefs,
                  shifts: card.fix.shift_availability,
                  answers: card.fix.answers,
                }}
              />
              <Button type="submit" size="lg">
                <Check aria-hidden />
                {t("submit")}
              </Button>
            </form>
          ) : (
            <p>{t("closed")}</p>
          )}
        </CardContent>
      </Card>
      <AppLink href={`/me/${token}`} className="text-sm underline">
        {t("back")}
      </AppLink>
    </section>
  );
}
