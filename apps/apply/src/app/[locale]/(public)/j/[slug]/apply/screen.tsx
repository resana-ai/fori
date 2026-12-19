/** @jsxImportSource hono/jsx */
"use no memo";
import { PageTitle, Button, Card, CardContent, Field, Input, Steps, AppLink } from "@/mobile/parts";
import { Check, Save, Trash2 } from "@/mobile/icons";
import { cookies } from "next/headers";
import { missing as notFound } from "@/mobile/render";
import { getLocale, getTranslations, setRequestLocale } from "next-intl/server";
import { Notice, param } from "@/mobile/notice";
import { PhoneSteps } from "@/mobile/phone-steps";
import { AgeField, type AnswerValues, CHECKBOX, QuestionFields } from "@/mobile/question-fields";
import { api } from "@/lib/api/client";
import { applicationPath, DRAFT_COOKIE, draftSession, isSession, proofFor } from "@/lib/apply-session";
import { PROOF_COOKIE } from "@/lib/constants";
import type { Opening } from "@/lib/types";

type Props = {
  params: Promise<{ locale: string; slug: string }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
};

export default async function ApplyPage({ params, searchParams }: Props) {
  const { locale, slug } = await params;
  setRequestLocale(locale);
  const t = await getTranslations("apply");
  const query = await searchParams;
  if (param(query, "error") === "application_stopped")
    return (
      <section className="flex flex-col gap-4">
        <PageTitle device="review">{t("title")}</PageTitle>
        <Notice error="application_stopped" />
      </section>
    );
  const client = await api();
  const { data, response } = await client.GET("/v1/public/openings/{slug}", {
    params: { path: { slug } },
  });
  if (response.status === 404 || !data) notFound();
  const opening = data as unknown as Opening;
  const jar = await cookies();
  const wanted = param(query, "step");
  const tracking = param(query, "t");
  const source = param(query, "src");
  const landing = applicationPath(slug, tracking, source);
  const canRestore = !param(query, "fresh") && wanted !== "phone" && wanted !== "code";
  const sessionId =
    param(query, "session") ?? (canRestore ? draftSession(jar.get(DRAFT_COOKIE)?.value, landing) : undefined);
  const back = applicationPath(slug, tracking, source, sessionId);
  const proof = canRestore ? proofFor(jar.get(PROOF_COOKIE)?.value, sessionId) : undefined;
  const resumed = isSession(sessionId)
    ? await client.GET("/v1/public/apply-sessions/{session_id}", {
        params: { path: { session_id: sessionId } },
        headers: proof ? { "X-Fori-Verification": proof } : undefined,
        cache: "no-store",
      })
    : undefined;
  const expired = resumed?.response.status === 422;
  const session = resumed?.data;
  const unavailable =
    sessionId &&
    !expired &&
    (!session ||
      session.id !== sessionId ||
      session.opening_id !== opening.opening_id ||
      session.requisition_id !== opening.requisition_id);
  const draft =
    !unavailable && proof && session?.phone_verified
      ? (session.answers_partial as AnswerValues & {
          name?: string;
          shift?: string[];
        })
      : undefined;
  const step = draft ? "form" : wanted === "code" ? "code" : "phone";
  const loc = (await getLocale()) as "fa" | "en";
  const steps = (["phone", "code", "answers"] as const).map((id) => ({
    id,
    label: t(`steps.${id}`),
  }));
  const current = step === "phone" ? 0 : step === "code" ? 1 : 2;
  const questions = opening.questions;
  return (
    <section className="flex flex-col gap-4">
      <PageTitle className="text-xl font-bold" device="review">
        {t("heading", { title: opening.title, branch: opening.branch.name })}
      </PageTitle>
      <Steps steps={steps} current={current} locale={loc} />
      {!unavailable ? (
        <Notice
          error={expired ? "otp_invalid" : param(query, "error")}
          notice={draft ? param(query, "notice") : undefined}
        />
      ) : null}
      <Card>
        <CardContent className="pt-6">
          {opening.status !== "open" || !questions ? (
            <p>{t("closed")}</p>
          ) : unavailable ? (
            <div className="grid gap-4">
              <p role="alert">{t("unavailable")}</p>
              <AppLink
                className="inline-flex min-h-11 items-center underline"
                href={landing + (landing.includes("?") ? "&" : "?") + "fresh=1"}
              >
                {t("restart")}
              </AppLink>
            </div>
          ) : step !== "form" ? (
            <>
              {sessionId ? <p className="mb-4 text-sm text-muted">{t("returning")}</p> : null}
              <PhoneSteps step={step} back={back} />
            </>
          ) : (
            <form method="post" data-application className="flex flex-col gap-5">
              <input type="hidden" name="_op" value="submitApplication" />
              <input type="hidden" name="back" value={back} />
              <input type="hidden" name="_idem" value={crypto.randomUUID()} />
              <input type="hidden" name="requisition_id" value={opening.requisition_id} />
              <input type="hidden" name="notice_version" value={opening.notice_version} />
              <AgeField initial={draft?.answers?.legal_age_band} />
              <Field icon="name" label={t("name")} required>
                <Input name="name" autoComplete="name" value={draft?.name} required minLength={2} maxLength={80} />
              </Field>
              <QuestionFields
                questions={questions}
                defaultBranch={opening.branch.id}
                values={{ ...draft, shifts: draft?.shifts ?? draft?.shift }}
              />
              <label className="flex items-start gap-3 text-sm">
                <input type="checkbox" name="pool" className={CHECKBOX} />
                <span>{t("pool")}</span>
              </label>
              <p className="text-xs text-muted">{t("consent")}</p>
              <Button type="submit" size="lg">
                <Check aria-hidden />
                {t("submit")}
              </Button>
              <Button type="submit" variant="outline" name="_intent" value="save" formNoValidate size="lg">
                <Save aria-hidden />
                {t("save")}
              </Button>
              <p className="text-xs leading-6 text-muted">{t("saving")}</p>
              <div data-age-stop>
                <p className="mb-4 text-sm">{t("stopHint")}</p>
                <Button type="submit" name="_intent" value="remove" formNoValidate size="lg" variant="outline">
                  <Trash2 aria-hidden />
                  {t("removeDraft")}
                </Button>
              </div>
            </form>
          )}
        </CardContent>
      </Card>
    </section>
  );
}
