import { Badge } from "@resana/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@resana/ui/card";
import { PanelArt } from "@/components/hiring-scene";
import { AppLink } from "@/components/app-link";
import { ProductIcon } from "@resana/ui/product-icon";
import { SkeletonCards } from "@resana/ui/skeleton";
import {
  ArrowLeftRight,
  ArrowRight,
  BookOpenCheck,
  BriefcaseBusiness,
  CalendarCheck,
  CalendarClock,
  CircleCheck,
  ClipboardList,
  Clock3,
  FileSignature,
  FileText,
  Gavel,
  HandCoins,
  History,
  MapPin,
  Milestone,
  NotebookPen,
  Phone,
  UserRoundCheck,
} from "lucide-react";
import { getLocale, getTranslations, setRequestLocale } from "next-intl/server";
import { Suspense } from "react";
import { ActionButton } from "@/components/action-form";
import { Status } from "@/components/status";
import { api } from "@/lib/api/client";
import { unwrap } from "@/lib/api/server";
import { bookingTime, formatter } from "@/lib/format";
import { payLine, type PayView } from "@/lib/pay";
import { payWords } from "@/lib/pay-words";
import { inviteToBook, undoDecision } from "../actions";
import { AddNoteForm } from "../application-forms";
import { KadrPicker } from "../kadr-picker";
import { DialApplicant } from "../dial-applicant";
import { readyOffers } from "../../offers/review";
import { SendForm } from "../../offers/send-form";
import { DecisionPanel } from "../decision-panel";

type Props = { params: Promise<{ locale: string; id: string }> };

interface Detail {
  id: string;
  applied_at: string;
  name: string;
  phone_masked: string;
  title: string;
  status: string;
  branch_prefs: { id: string; name: string }[];
  verdicts: { branch_id: string; result: string; candidate_text?: string }[];
  answers: Record<string, unknown>;
  shift_availability: string[];
  shifts: { key: string; name: string; start: string; end: string }[];
  bookings: {
    id: string;
    status: string;
    slot_id: string;
    starts_at?: string;
    display: string;
    kind: string;
    late: boolean;
    confirmation: string | null;
  }[];
  notes: { id: string; body: string; author_id: string; created_at: string; transcript_status: string }[];
  decisions: {
    id: string;
    type: string;
    reason_code: string | null;
    decided_at: string;
    can_undo: boolean;
    undone_at: string | null;
  }[];
  pending_outcome: string | null;
  offer: { id: string; status: string; start_status: string; start_date: string; pay: PayView } | null;
  kadr_transferred?: boolean;
  can: { decide: boolean; call: boolean; review_offer: boolean; kadr_transfer?: boolean };
}

function nextAction(detail: Detail, ready: boolean, booked: boolean) {
  if (detail.pending_outcome === "queued" || detail.pending_outcome === "ready") return "pendingOutcome";
  if (detail.offer?.status === "draft") return ready ? "reviewOffer" : "approval";
  if (detail.status === "offered") return "awaitAnswer";
  if (detail.status === "hired") return detail.offer?.start_status === "pending" ? "firstDay" : "notes";
  if (booked) return "attendance";
  if (detail.can.decide) {
    if (["interviewed", "trial", "on_hold"].includes(detail.status)) return "decision";
    if (["eligible", "waitlisted"].includes(detail.status)) return "invite";
  }
  return "notes";
}

export async function generateMetadata({ params }: Props) {
  const { locale } = await params;
  const t = await getTranslations({ locale, namespace: "applications" });
  return { title: t("detail") };
}

async function KadrTransfer({ id }: { id: string }) {
  const t = await getTranslations("applications");
  const client = await api();
  const { data: jobs } = await client.GET("/v1/applications/{application_id}/kadr-job-search", {
    params: { path: { application_id: id }, query: { limit: 20 } },
  });
  return (
    <Card className="referral-strip">
      <CardHeader>
        <CardTitle icon={false} className="flex items-center gap-2">
          <ProductIcon product="kadr" size={24} /> <ArrowLeftRight aria-hidden className="size-4 text-product" />
          {t("kadrTitle")}
        </CardTitle>
      </CardHeader>
      <CardContent className="text-sm">
        <KadrPicker id={id} initial={jobs ?? null} />
      </CardContent>
    </Card>
  );
}

async function Application({ id }: { id: string }) {
  const t = await getTranslations("applications");
  const f = formatter(await getLocale());
  const words = await payWords();
  const client = await api();
  const detail = unwrap(
    await client.GET("/v1/applications/{application_id}", { params: { path: { application_id: id } } }),
  ) as unknown as Detail;
  const timeline = unwrap(
    await client.GET("/v1/applications/{application_id}/timeline", { params: { path: { application_id: id } } }),
  );
  const names = Object.fromEntries(detail.branch_prefs.map((b) => [b.id, b.name]));
  const shifts = detail.shifts.filter((s) => detail.shift_availability.includes(s.key));
  const live = detail.decisions.filter((d) => !d.undone_at);
  const status = await getTranslations("status");
  const current = detail.status;
  const ready = detail.can.review_offer ? await readyOffers(id) : [];
  const booked = detail.bookings.find((b) => b.status === "booked" || b.status === "confirmed");
  const draft = detail.offer?.status === "draft";
  const next = nextAction(detail, ready.length > 0, !!booked);
  const stages = [
    { value: "submitted", icon: FileText },
    {
      value: ["eligible", "needs_review", "not_eligible", "waitlisted"].includes(current) ? current : "eligible",
      icon: ClipboardList,
    },
    { value: "booked", icon: CalendarCheck },
    { value: ["interviewed", "trial", "on_hold"].includes(current) ? current : "interviewed", icon: UserRoundCheck },
    { value: "offered", icon: FileSignature },
    { value: ["rejected", "withdrawn"].includes(current) ? current : "hired", icon: Milestone },
  ];
  return (
    <article className="applicant-desk">
      <div className="record-path">
        <AppLink href="/applications" className="inline-flex items-center gap-2">
          <ArrowRight className="size-4 ltr:rotate-180" aria-hidden /> {t("title")}
        </AppLink>
        <span aria-hidden>/</span> {t("detail")}
        <time dateTime={detail.applied_at} className="ms-auto">
          {t("applied")} · {f.dateTime(detail.applied_at)}
        </time>
      </div>
      <section className="record-identity">
        <header className="record-intro">
          <span className="record-initials" aria-hidden>
            {detail.name
              .split(/\s+/)
              .slice(0, 2)
              .map((part) => part[0])
              .join(" ")}
          </span>
          <div className="min-w-0 grow">
            <div className="flex flex-wrap items-center gap-3">
              <h1>{detail.name}</h1> <Status value={current} />
              {detail.kadr_transferred ? (
                <Badge tone="success">
                  <CircleCheck aria-hidden /> {t("kadrSent")}
                </Badge>
              ) : null}
            </div>
            <ul className="record-facts">
              <li>
                <BriefcaseBusiness />
                {detail.title}
              </li>
              <li>
                <MapPin />
                {Object.values(names).join("، ") || "—"}
              </li>
              <li>
                {!detail.can.call ? <Phone aria-hidden /> : null}
                <bdi dir="ltr">{f.digits(detail.phone_masked)}</bdi>
                {detail.can.call ? <DialApplicant id={id} /> : null}
              </li>
              <li>
                <Clock3 />
                {shifts.length
                  ? shifts.map((shift) => (
                      <span className="inline-flex items-center gap-1" key={shift.key}>
                        <bdi>{shift.name}</bdi>
                        <bdi dir="ltr">
                          {f.digits(shift.start)}–{f.digits(shift.end)}
                        </bdi>
                      </span>
                    ))
                  : t("shifts") + " —"}
              </li>
            </ul>
          </div>
          <div className="record-illustration">
            <PanelArt
              initial={["offered", "hired"].includes(current) ? 2 : ["submitted", "eligible"].includes(current) ? 0 : 1}
            />
          </div>
        </header>
        <ol className="record-stages" aria-label={t("status")}>
          {stages.map(({ value, icon: Icon }) => (
            <li key={value} aria-current={value === current ? "step" : undefined}>
              <Icon aria-hidden />
              <span className="max-sm:sr-only">{status.has(value) ? status(value) : value}</span>
            </li>
          ))}
        </ol>
      </section>
      <section aria-labelledby="next-step" className="record-next">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 id="next-step" className="inline-flex flex-wrap items-center gap-2 text-sm font-semibold">
            <BookOpenCheck aria-hidden className="size-4" /> {t("nextAction")} <span aria-hidden>·</span>{" "}
            {t(`next.${next}`)}
          </h2>
          {next === "invite" ? (
            <ActionButton action={inviteToBook} fields={{ application_id: id }}>
              {t("invite")}
            </ActionButton>
          ) : null}
          {next === "attendance" && booked ? (
            <AppLink
              className="inline-flex min-h-11 items-center font-medium underline"
              href={`/today/${booked.slot_id}`}
            >
              {bookingTime(booked, f)}
            </AppLink>
          ) : null}
          {next === "firstDay" && detail.can.decide ? (
            <AppLink className="inline-flex min-h-11 items-center font-medium underline" href="/offers">
              {t("offer")}
            </AppLink>
          ) : null}
          <a
            className="inline-flex min-h-11 items-center gap-2 text-sm text-muted hover:underline"
            href="#applicant-notes"
          >
            <NotebookPen aria-hidden className="size-4" />
            {t("notes")} · {f.number(detail.notes.length)}
          </a>
        </div>
        {detail.notes.length > 0 ? (
          <p className="line-clamp-2 leading-6 text-sm text-muted [overflow-wrap:anywhere]" dir="auto">
            {detail.notes.at(-1)?.body || t("voicePending")}
          </p>
        ) : null}
        {next === "decision" ? <DecisionPanel applicationId={id} /> : null}
        {ready.length ? <SendForm drafts={ready} /> : null}
      </section>
      <div className="record-content">
        <div className="grid min-w-0 content-start gap-4">
          {(typeof detail.answers.shift_coverage === "number" || detail.verdicts.length > 0) && (
            <section className="flex flex-wrap items-center gap-3 text-sm">
              {typeof detail.answers.shift_coverage === "number" ? (
                <p>
                  {t("coverage")}: {f.number(detail.answers.shift_coverage)}
                </p>
              ) : null}
              <ul className="flex flex-col gap-1">
                {detail.verdicts.map((v) => (
                  <li key={v.branch_id} className="flex flex-wrap items-center gap-2">
                    <Badge tone={v.result === "eligible" ? "product" : "neutral"}>
                      {names[v.branch_id] ?? v.branch_id}
                    </Badge>
                    <span className="text-muted">{v.result === "eligible" ? t("eligibleHere") : v.candidate_text}</span>
                  </li>
                ))}
              </ul>
            </section>
          )}
          {detail.can.kadr_transfer ? (
            <Suspense fallback={<SkeletonCards count={1} />}>
              <KadrTransfer id={id} />
            </Suspense>
          ) : null}
          <Card>
            <CardHeader>
              <CardTitle icon={false}>
                <CalendarClock /> {t("bookings")} <span>{f.number(detail.bookings.length)}</span>
              </CardTitle>
            </CardHeader>
            <CardContent>
              {detail.bookings.length === 0 ? (
                <div className="flex flex-wrap items-center gap-3">
                  <p className="text-muted">{t("noBooking")}</p>
                </div>
              ) : (
                <ul className="flex flex-col gap-2 text-sm">
                  {detail.bookings.map((b) => (
                    <li key={b.id} className="flex flex-wrap items-center gap-2">
                      <Status value={b.status} /> <span>{bookingTime(b, f)}</span>
                      {b.late ? <Badge tone="warning">{t("late")}</Badge> : null}
                    </li>
                  ))}
                </ul>
              )}
            </CardContent>
          </Card>
          <Card id="applicant-notes" className="scroll-mt-24">
            <CardHeader>
              <CardTitle icon={false}>
                <NotebookPen /> {t("notes")} <span>{f.number(detail.notes.length)}</span>
              </CardTitle>
            </CardHeader>
            <CardContent className="flex flex-col gap-4">
              <ul className="flex flex-col gap-2 text-sm">
                {detail.notes.map((n) => (
                  <li key={n.id} className="rounded-lg bg-surface-2 p-3">
                    <p className="whitespace-pre-line [overflow-wrap:anywhere]">{n.body || t("voicePending")}</p>
                    <p className="mt-1 text-xs text-muted">{f.dateTime(n.created_at)}</p>
                  </li>
                ))}
              </ul>
              <AddNoteForm id={id} />
            </CardContent>
          </Card>
        </div>
        <div className="grid min-w-0 content-start gap-4">
          {live.length > 0 ? (
            <Card>
              <CardHeader>
                <CardTitle icon={false}>
                  <Gavel aria-hidden className="me-2 inline-block size-4 shrink-0 align-[-0.15em] text-muted" />
                  {t("decisions")}
                </CardTitle>
              </CardHeader>
              <CardContent>
                <ul className="flex flex-col gap-2 text-sm">
                  {live.map((d) => (
                    <li key={d.id} className="flex flex-wrap items-center gap-2">
                      <Badge tone="product">{t(`decide.${d.type}`)}</Badge>
                      <span className="text-muted">{f.dateTime(d.decided_at)}</span>
                      {d.can_undo ? (
                        <ActionButton size="sm" variant="ghost" action={undoDecision} fields={{ decision_id: d.id }}>
                          {t("undo")}
                        </ActionButton>
                      ) : null}
                    </li>
                  ))}
                </ul>
              </CardContent>
            </Card>
          ) : null}
          {detail.offer && !draft ? (
            <Card>
              <CardHeader>
                <CardTitle icon={false} className="flex items-center gap-2">
                  <HandCoins aria-hidden className="me-2 inline-block size-4 shrink-0 align-[-0.15em] text-muted" />
                  {t("offer")} <Status value={detail.offer.status} />
                </CardTitle>
              </CardHeader>
              <CardContent className="text-sm">
                {payLine(detail.offer.pay, f, words)} · {t("starts", { date: f.date(detail.offer.start_date) })}
              </CardContent>
            </Card>
          ) : null}
          <Card>
            <CardHeader>
              <CardTitle icon={false}>
                <History /> {t("timeline")}
              </CardTitle>
            </CardHeader>
            <CardContent>
              <ol className="role-log">
                {timeline.map((event, index) => (
                  <li key={`${String(event.kind)}-${index}`} className="flex justify-between gap-2">
                    <span>
                      {t.has(`events.${String(event.kind)}`) ? t(`events.${String(event.kind)}`) : String(event.kind)}
                    </span>
                    <span className="text-muted">{f.dateTime(String(event.at))}</span>
                  </li>
                ))}
              </ol>
            </CardContent>
          </Card>
        </div>
      </div>
    </article>
  );
}

export default async function ApplicationPage({ params }: Props) {
  const { locale, id } = await params;
  setRequestLocale(locale);
  const t = await getTranslations("applications");
  return (
    <>
      <Suspense fallback={<SkeletonCards count={3} label={t("loading")} />}>
        <Application id={id} />
      </Suspense>
    </>
  );
}
