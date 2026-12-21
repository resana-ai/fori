import { AppLink } from "@/components/app-link";
import { DialApplicant } from "../../applications/dial-applicant";
import { completeTask } from "../../tasks/actions";
import { filterQuery, slotFilters } from "../slot-filters";
import { Badge } from "@resana/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@resana/ui/card";
import { Field } from "@resana/ui/field";
import { Input } from "@resana/ui/input";
import { PageHeader } from "@resana/ui/page-header";
import { SkeletonCards } from "@resana/ui/skeleton";
import { Table, TBody, TD, TH, THead, TR } from "@resana/ui/table";
import { CircleCheck, Clock, ArrowRight } from "lucide-react";
import { connection } from "next/server";
import { getLocale, getTranslations, setRequestLocale } from "next-intl/server";
import { Suspense } from "react";
import { ActionButton, ActionForm, SubmitButton } from "@/components/action-form";
import { Status } from "@/components/status";
import { api } from "@/lib/api/client";
import { unwrap } from "@/lib/api/server";
import { formatter } from "@/lib/format";
import { QrCheckIn } from "@/components/qr-check-in";
import { checkInByCode, checkInByHand, checkInByQr, markNoShow, undoCheckIn } from "../actions";

type Props = {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
  params: Promise<{ locale: string; slotId: string }>;
};

export async function generateMetadata({ params }: Props) {
  const { locale } = await params;
  const t = await getTranslations({ locale, namespace: "today" });
  return { title: t("attendance") };
}

async function Attendance({ slotId, searchParams }: { slotId: string; searchParams: Props["searchParams"] }) {
  await connection(); // "now" below is per request
  const t = await getTranslations("today");
  const f = formatter(await getLocale());
  const { slot, rows } = unwrap(
    await (await api()).GET("/v1/slots/{slot_id}/attendance", { params: { path: { slot_id: slotId } } }),
  );
  const query = await searchParams;
  const suffix = filterQuery(
    slotFilters({
      get: (key) => {
        const value = query[key];
        return typeof value === "string" ? value : null;
      },
    }),
  );
  const started = new Date(slot.starts_at) <= new Date();
  return (
    <div className="flex min-w-0 flex-col gap-6">
      <AppLink
        href={`/today${suffix}`}
        className="inline-flex min-h-11 items-center gap-2 self-start text-sm font-semibold hover:underline"
      >
        <ArrowRight aria-hidden className="size-4 ltr:rotate-180" /> {t("back")}
      </AppLink>
      <Card>
        <CardHeader>
          <CardTitle icon={false}>
            <CircleCheck aria-hidden className="me-2 inline-block size-4 shrink-0 align-[-0.15em] text-muted" />
            {t("checkInTitle")}
          </CardTitle>
        </CardHeader>
        <CardContent className="flex flex-col gap-4">
          <ActionForm
            action={checkInByCode}
            reset
            className="flex flex-wrap items-end gap-3"
            aria-label={t("checkInTitle")}
          >
            <input type="hidden" name="slot_id" value={slot.id} />
            <Field label={t("code")} hint={t("codeHint")}>
              <Input name="code" inputMode="numeric" autoComplete="off" maxLength={4} required ltr className="w-32" />
            </Field>
            <SubmitButton>{t("checkIn")}</SubmitButton>
          </ActionForm>
          <QrCheckIn slotId={slot.id} action={checkInByQr} />
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle icon={false} className="flex flex-wrap items-center gap-2">
            <Clock aria-hidden className="me-2 inline-block size-4 shrink-0 align-[-0.15em] text-muted" />
            <bdi>{slot.branch_name}</bdi> <Badge tone="neutral">{f.time(slot.starts_at)}</Badge>
            <Badge tone="info" dir="ltr">
              {f.number(slot.booked)} / {f.number(slot.effective_capacity)}
            </Badge>
          </CardTitle>
        </CardHeader>
        <CardContent>
          {rows.length === 0 ? (
            <p className="text-muted">{t("nobody")}</p>
          ) : (
            <Table aria-label={t("attendance")}>
              <THead>
                <TR>
                  <TH>{t("name")}</TH>
                  <TH>{t("phone")}</TH>
                  <TH>{t("status")}</TH>
                  <TH>{t("confirmation")}</TH>
                  <TH>
                    <span className="sr-only">{t("actions")}</span>
                  </TH>
                </TR>
              </THead>
              <TBody>
                {rows.map((row, index) => (
                  <TR key={row.booking_id ?? `walk-in-${index}`}>
                    <TD mobileLabel={t("name")} className="font-medium">
                      {row.application_id ? (
                        <AppLink href={`/applications/${row.application_id}`} className="underline underline-offset-4">
                          <bdi>{row.first_name}</bdi>
                        </AppLink>
                      ) : (
                        row.first_name
                      )}
                      {row.call_flag ? (
                        <Badge tone="danger" className="ms-2">
                          {t("callFlag")}
                        </Badge>
                      ) : null}
                      {row.late ? (
                        <Badge tone="warning" className="ms-2">
                          {t("late")}
                        </Badge>
                      ) : null}
                    </TD>
                    <TD mobileLabel={t("phone")}>
                      <bdi dir="ltr">{f.digits(row.phone_masked)}</bdi>
                    </TD>
                    <TD mobileLabel={t("status")}>
                      {row.pending_consent ? (
                        <Badge tone="warning">{t("pendingConsent")}</Badge>
                      ) : (
                        <Status value={row.status} />
                      )}
                    </TD>
                    <TD mobileLabel={t("confirmation")}>{row.confirmation ? t(`answers.${row.confirmation}`) : "—"}</TD>
                    <TD mobileLabel={null}>
                      <div className="flex flex-wrap items-center justify-start gap-2 md:justify-end">
                        {row.application_id && row.call_flag ? <DialApplicant id={row.application_id} /> : null}
                        {row.call_task_id ? (
                          <ActionButton
                            action={completeTask}
                            fields={{ task_id: row.call_task_id }}
                            size="sm"
                            confirm={{
                              title: t("called", { name: row.first_name }),
                              description: t("finishHint"),
                              label: t("finish"),
                            }}
                          >
                            {t("finish")}
                          </ActionButton>
                        ) : null}
                        {row.booking_id && (row.status === "booked" || row.status === "confirmed") ? (
                          <>
                            <ActionButton
                              size="sm"
                              variant={row.call_task_id ? "outline" : "primary"}
                              action={checkInByHand}
                              fields={{ booking_id: row.booking_id }}
                            >
                              {t("checkIn")}
                            </ActionButton>
                            {started ? (
                              <ActionButton
                                size="sm"
                                variant="outline"
                                action={markNoShow}
                                fields={{ booking_id: row.booking_id }}
                              >
                                {t("noShow")}
                              </ActionButton>
                            ) : null}
                          </>
                        ) : null}
                        {row.booking_id && row.status === "attended" && !row.walk_in ? (
                          <ActionButton
                            size="sm"
                            variant="ghost"
                            action={undoCheckIn}
                            fields={{ booking_id: row.booking_id }}
                          >
                            {t("undo")}
                          </ActionButton>
                        ) : null}
                      </div>
                    </TD>
                  </TR>
                ))}
              </TBody>
            </Table>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

export default async function SlotPage({ params, searchParams }: Props) {
  const { locale, slotId } = await params;
  setRequestLocale(locale);
  const t = await getTranslations("today");
  return (
    <>
      <PageHeader title={t("attendance")} />
      <Suspense fallback={<SkeletonCards count={2} label={t("loading")} />}>
        <Attendance slotId={slotId} searchParams={searchParams} />
      </Suspense>
    </>
  );
}
