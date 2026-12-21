import { Alert } from "@resana/ui/alert";
import { Badge, type BadgeTone } from "@resana/ui/badge";
import { Button } from "@resana/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@resana/ui/card";
import { EmptyState } from "@resana/ui/empty-state";
import { PageHeader } from "@resana/ui/page-header";
import { SkeletonCards } from "@resana/ui/skeleton";
import { UserRound, Users } from "lucide-react";
import { getLocale, getTranslations, setRequestLocale } from "next-intl/server";
import { Suspense } from "react";
import { ActionButton } from "@/components/action-form";
import { AppLink } from "@/components/app-link";
import { Status } from "@/components/status";
import { api } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";
import { unwrap } from "@/lib/api/server";
import { BRAND_ID } from "@/lib/constants";
import { type Formatter, formatter } from "@/lib/format";
import { changeReplacement } from "../actions";
import { AskForm } from "./ask-form";

type Props = { params: Promise<{ locale: string; id: string }> };
type Facts = components["schemas"]["Facts"];

const ANSWERS: Record<string, BadgeTone> = { open: "info", yes: "success", no: "neutral", late: "warning" };

export async function generateMetadata({ params }: Props) {
  const { locale } = await params;
  const t = await getTranslations({ locale, namespace: "replacements" });
  return { title: t("title") };
}

/** The facts the order is made of, in that order, in words. */
async function factsOf(facts: Facts, f: Formatter): Promise<{ text: string; good: boolean }[]> {
  const t = await getTranslations("replacements.facts");
  const distance = facts.distance_km == null ? t("noDistance") : t("distance", { km: f.number(facts.distance_km) });
  return [
    { text: t(facts.shift_suits ? "shiftSuits" : "otherShift"), good: facts.shift_suits },
    { text: t(facts.interviewed ? "interviewed" : "notInterviewed"), good: facts.interviewed },
    { text: facts.chose_branch ? t("choseBranch") : distance, good: facts.chose_branch },
    ...(facts.free_in_time ? [] : [{ text: t("freeFrom", { date: f.date(facts.free_from) }), good: false }]),
    { text: t("applied", { date: f.date(facts.applied_at) }), good: false },
  ];
}

async function Replacement({ id }: { id: string }) {
  const t = await getTranslations("replacements");
  const f = formatter(await getLocale());
  const row = unwrap(
    await (await api()).GET("/v1/replacements/{replacement_id}", { params: { path: { replacement_id: id } } }),
  );
  const people = await Promise.all(
    row.candidates.map(async (person) => ({
      id: person.application_id,
      name: person.applicant.first_name,
      phone: f.digits(person.applicant.phone_last4),
      status: person.application_status,
      facts: await factsOf(person.facts, f),
    })),
  );
  const taker = row.invites.find((invite) => invite.application_id === row.taken_by);
  const seen = taker ? !["eligible", "waitlisted", "booked"].includes(taker.application_status) : false;
  const step = (name: "offer" | "reopen" | "close", variant: "primary" | "outline" = "outline") => (
    <ActionButton variant={variant} action={changeReplacement} fields={{ replacement_id: row.id, step: name }}>
      {t(`steps.${name}`)}
    </ActionButton>
  );
  return (
    <div className="flex flex-col gap-6">
      <Card>
        <CardHeader>
          <CardTitle className="flex flex-wrap items-center gap-2">
            <bdi>{row.role_title}</bdi>
            <Status value={row.status} />
          </CardTitle>
          <p className="text-sm text-muted">
            <bdi>{row.branch.name}</bdi> · {row.shift_label} · {t("startsOn", { date: f.date(row.start_date) })}
          </p>
        </CardHeader>
        <CardContent className="flex flex-col gap-4">
          <p className="text-sm">{t(`reasonLong.${row.reason}`)}</p>
          {taker ? (
            <Alert tone="success" title={t("takenTitle", { name: taker.applicant.first_name })}>
              {row.new_offer_id ? t("takenOffer") : seen ? t("takenSeen") : t("takenUnseen")}
            </Alert>
          ) : null}
          <div className="flex flex-wrap gap-2">
            {taker && row.new_offer_id ? (
              <Button asChild>
                <AppLink href="/offers">{t("toOffers")}</AppLink>
              </Button>
            ) : null}
            {taker && !row.new_offer_id && seen ? step("offer", "primary") : null}
            {taker && !seen ? (
              <Button asChild>
                <AppLink href={`/applications/${taker.application_id}`}>{t("toApplicant")}</AppLink>
              </Button>
            ) : null}
            {row.status === "open" ? step("close") : row.new_offer_id ? null : step("reopen")}
          </div>
        </CardContent>
      </Card>
      {row.status === "open" ? (
        <Card>
          <CardHeader>
            <CardTitle>
              <Users aria-hidden className="me-2 inline-block size-4 shrink-0 align-[-0.15em] text-muted" />
              {t("candidates")}
            </CardTitle>
            <p className="text-sm text-muted">{t("orderHint")}</p>
          </CardHeader>
          <CardContent>
            {people.length === 0 ? (
              <EmptyState
                art="people"
                product={BRAND_ID}
                locale={f.locale}
                title={t("noCandidates")}
                description={t("noCandidatesBody")}
              />
            ) : (
              <AskForm id={row.id} people={people} most={row.max_asked_at_once} />
            )}
          </CardContent>
        </Card>
      ) : null}
      {row.invites.length > 0 ? (
        <Card>
          <CardHeader>
            <CardTitle>
              <UserRound aria-hidden className="me-2 inline-block size-4 shrink-0 align-[-0.15em] text-muted" />
              {t("askedTitle")}
            </CardTitle>
          </CardHeader>
          <CardContent>
            <ul className="divide-y divide-line">
              {row.invites.map((invite) => (
                <li key={invite.application_id} className="flex flex-wrap items-center justify-between gap-2 py-3">
                  <AppLink href={`/applications/${invite.application_id}`} className="font-medium hover:underline">
                    <bdi>{invite.applicant.first_name}</bdi>{" "}
                    <span className="text-muted" dir="ltr">
                      …{f.digits(invite.applicant.phone_last4)}
                    </span>
                  </AppLink>
                  <span className="flex flex-wrap items-center gap-2 text-sm text-muted">
                    {invite.answered_at
                      ? f.dateTime(invite.answered_at)
                      : t("answerUntil", { when: f.dateTime(invite.expires_at) })}
                    <Badge tone={ANSWERS[invite.state] ?? "neutral"}>{t(`answers.${invite.state}`)}</Badge>
                  </span>
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>
      ) : null}
    </div>
  );
}

export default async function ReplacementPage({ params }: Props) {
  const { locale, id } = await params;
  setRequestLocale(locale);
  const t = await getTranslations("replacements");
  return (
    <>
      <PageHeader title={t("one")} description={t("oneBody")} />
      <Suspense fallback={<SkeletonCards count={2} label={t("loading")} />}>
        <Replacement id={id} />
      </Suspense>
    </>
  );
}
