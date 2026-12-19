/** @jsxImportSource hono/jsx */
"use no memo";
import { mapLink } from "@/mobile/parts";
import {
  Badge,
  type BadgeTone,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Field,
  Textarea,
  AppLink,
} from "@/mobile/parts";
import { BellRing, Briefcase, CalendarPlus, CalendarSync, Check, Send, SquareArrowOutUpRight, X } from "@/mobile/icons";
import { cookies } from "next/headers";
import { bookingAttempt } from "@/lib/booking";
import { getLocale, getTranslations } from "next-intl/server";
import { TokenFields } from "@/mobile/expired";
import { api } from "@/lib/api/client";
import { formatter } from "@/lib/format";
import type { BookingView, Card as Application, SlotChoice } from "@/lib/types";

// Positive states use the product tone, the accent of the whole apply site.
const TONE: Record<string, BadgeTone> = {
  eligible: "info",
  needs_review: "warning",
  waitlisted: "warning",
  booked: "product",
  interviewed: "product",
  trial: "product",
  offered: "product",
  hired: "product",
};

async function statusLabel(status: string, fallback: string): Promise<string> {
  const s = await getTranslations("status");
  return s.has(status) ? s(status) : fallback;
}

export async function StatusCard({ card }: { card: Application }) {
  const t = await getTranslations("portal");
  return (
    <Card>
      <CardHeader className="flex flex-row items-start justify-between gap-3">
        <div className="flex flex-col gap-1">
          <p className="text-xs text-muted">{t("current")}</p>
          <CardTitle className="text-lg">{card.title}</CardTitle>
        </div>
        <Badge tone={TONE[card.status] ?? "neutral"}>{await statusLabel(card.status, card.status_label)}</Badge>
      </CardHeader>
      {card.verdicts.length > 0 ? (
        <CardContent>
          <ul className="flex flex-col gap-2 text-sm">
            {card.verdicts.map((v) => (
              <li key={v.branch_id} className="flex flex-col gap-0.5">
                <span className="flex items-center gap-2">
                  <span className="font-medium">{v.branch_name}</span>
                  <Badge
                    tone={v.result === "eligible" ? "product" : v.result === "needs_review" ? "warning" : "neutral"}
                  >
                    {t.has(`result.${v.result}`) ? t(`result.${v.result}`) : v.result}
                  </Badge>
                </span>
                {v.result !== "eligible" && v.candidate_text ? (
                  <span className="text-muted">{v.candidate_text}</span>
                ) : null}
                {v.result === "eligible" &&
                v.booking_open === false &&
                (card.status === "eligible" || card.status === "waitlisted") ? (
                  <span className="text-muted">{t("slots.closed")}</span>
                ) : null}
              </li>
            ))}
          </ul>
        </CardContent>
      ) : null}
    </Card>
  );
}

async function retryKey(slot: string) {
  const saved = (await cookies()).get("fori_booking_attempt")?.value;
  if (!saved) return null;
  try {
    const tuple: unknown = JSON.parse(saved);
    return Array.isArray(tuple) && tuple[0] === slot && typeof tuple[1] === "string" ? bookingAttempt(tuple[1]) : null;
  } catch {
    return null;
  }
}

export async function BookingCard({ booking, token }: { booking: BookingView; token: string }) {
  const t = await getTranslations("portal.booking");
  const map = mapLink(booking.branch.map_url);
  const locale = await getLocale();
  const retry = booking.status === "held" ? await retryKey(booking.slot.slot_id) : null;
  const f = formatter(await getLocale());
  return (
    <Card tone="flow">
      <CardHeader>
        <CardTitle className="text-base">{t(booking.slot.kind === "trial_shift" ? "trial" : "interview")}</CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-3 text-sm">
        <time dateTime={booking.slot.starts_at} className="text-lg font-bold">
          {f.slot(booking.slot)}
        </time>
        <p>
          {booking.branch.name} — {booking.branch.address_text}
          {map ? (
            <>
              {" "}
              <a href={map} target="_blank" rel="noopener noreferrer" className="underline">
                {t("map")}
              </a>
            </>
          ) : null}
        </p>
        {booking.status === "held" ? (
          <div className="grid gap-2">
            <p role="status" className="text-warning-fg">
              {t("held")}
            </p>
            {booking.hold_expires_at && <p>{t("expires", { when: f.dateTime(booking.hold_expires_at) })}</p>}
            {retry && (
              <form method="post">
                <input type="hidden" name="_op" value="book" />
                <input type="hidden" name="token" value={token} />
                <input type="hidden" name="slot_id" value={booking.slot.slot_id} />
                <input type="hidden" name="_idem" value={retry} />
                <Button type="submit">{t("retry")}</Button>
              </form>
            )}
            <Button asChild variant="outline">
              <a href={`${locale === "en" ? "/en" : ""}/me/${token}`}>{t("refresh")}</a>
            </Button>
          </div>
        ) : (
          <p className="grid gap-1 rounded-control border border-line p-3">
            <strong>{t("receipt")}</strong>
            <bdi dir="ltr" data-booking-reference className="break-all font-mono">
              {booking.booking_id}
            </bdi>
          </p>
        )}
        {booking.qr_svg ? (
          <figure className="flex flex-col items-center gap-2">
            {/* eslint-disable-next-line @next/next/no-img-element -- an inline SVG from the API, not a remote image */}
            <img
              src={`data:image/svg+xml;utf8,${encodeURIComponent(booking.qr_svg)}`}
              alt={t("qrAlt")}
              width={208}
              height={208}
              className="rounded-control border border-line bg-white p-2"
            />
            <figcaption className="text-center text-muted">{t("code")}</figcaption>
          </figure>
        ) : null}
        {booking.proposed ? (
          <div className="flex flex-col gap-2 rounded-control border border-line p-3">
            <p>{t("proposed", { when: f.slot(booking.proposed) })}</p>
            <div className="flex gap-2">
              {(["accept", "decline"] as const).map((answer) => (
                <form method="post" key={answer}>
                  <input type="hidden" name="_op" value="answerMove" />
                  <TokenFields token={token} />
                  <input type="hidden" name="answer" value={answer} />
                  <Button type="submit" size="sm" variant={answer === "accept" ? "product" : "outline"}>
                    {t(answer)}
                  </Button>
                </form>
              ))}
            </div>
          </div>
        ) : null}
        <div className="flex flex-wrap gap-2">
          {booking.status !== "held" && booking.reschedules_left > 0 ? (
            <Button asChild variant="outline">
              <AppLink href={`/c/${token}?step=reschedule`}>
                <CalendarSync aria-hidden />
                {t("change", { left: f.digits(booking.reschedules_left) })}
              </AppLink>
            </Button>
          ) : null}
          <form method="post">
            <input type="hidden" name="_op" value="cancelBooking" />
            <TokenFields token={token} />
            <Button type="submit" variant="danger-ghost">
              <X aria-hidden />
              {t("cancel")}
            </Button>
          </form>
        </div>
      </CardContent>
    </Card>
  );
}

export async function SlotsCard({
  card,
  token,
  alternatives,
}: {
  card: Application;
  token: string;
  alternatives?: boolean;
}) {
  const t = await getTranslations("portal.slots");
  const f = formatter(await getLocale());
  const { data } = await (
    await api()
  ).GET("/v1/public/applications/{token}/slots", {
    params: { path: { token }, query: { kind: "group_interview" } },
  });
  const slots = ((data ?? []) as unknown as SlotChoice[]).filter(
    (slot) => slot.seats_left == null || slot.seats_left > 0,
  );
  const waiting = new Set(card.waitlist.map((w) => w.branch_id));
  const eligible = card.verdicts.filter(
    (v) => v.result === "eligible" && v.booking_open !== false && !waiting.has(v.branch_id),
  );
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">{t(alternatives && slots.length ? "alternatives" : "title")}</CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        {slots.length > 0 ? (
          <ul className="flex flex-col gap-2">
            {slots.map((slot) => (
              <li key={slot.slot_id}>
                <form
                  method="post"

                  className="flex items-center justify-between gap-3 rounded-control border border-line p-3"
                >
                  <input type="hidden" name="_op" value="book" />
                  <TokenFields token={token} />
                  <input type="hidden" name="slot_id" value={slot.slot_id} />
                  <span className="flex flex-col text-sm">
                    <time dateTime={slot.starts_at} className="font-medium">
                      {f.slot(slot)}
                    </time>
                    <span className="text-muted">
                      {slot.branch_name}
                      {slot.seats_left !== undefined ? ` — ${t("seats", { count: f.digits(slot.seats_left) })}` : ""}
                    </span>
                  </span>
                  <Button type="submit" size="sm" variant="product">
                    <CalendarPlus aria-hidden />
                    {t("book")}
                  </Button>
                </form>
              </li>
            ))}
          </ul>
        ) : (
          <>
            <p className="text-sm text-muted">{t(eligible.length ? "none" : "empty")}</p>
            {eligible.map((v) => (
              <form method="post" key={v.branch_id}>
                <input type="hidden" name="_op" value="joinWaitlist" />
                <TokenFields token={token} />
                <input type="hidden" name="branch_id" value={v.branch_id} />
                <Button type="submit" variant="outline" block>
                  <BellRing aria-hidden />
                  {t("waitlist", { branch: v.branch_name })}
                </Button>
              </form>
            ))}
          </>
        )}
      </CardContent>
    </Card>
  );
}

export async function WaitlistCard({ card, token }: { card: Application; token: string }) {
  const t = await getTranslations("portal.waitlist");
  const f = formatter(await getLocale());
  return (
    <Card>
      <CardContent className="flex flex-col gap-2 pt-6 text-sm">
        {card.waitlist.map((w) =>
          w.status === "offered" ? (
            <div key={w.entry_id} className="flex flex-col gap-2">
              <p className="font-medium">
                {t("offered", { branch: w.branch_name, until: f.time(w.offer_expires_at) })}
              </p>
              <Button asChild variant="product">
                <AppLink href={`/w/${token}`}>
                  <SquareArrowOutUpRight aria-hidden />
                  {t("answer")}
                </AppLink>
              </Button>
            </div>
          ) : (
            <p key={w.entry_id}>{t("waiting", { branch: w.branch_name })}</p>
          ),
        )}
      </CardContent>
    </Card>
  );
}

export async function OfferCard({ offer, token }: { offer: NonNullable<Application["offer"]>; token: string }) {
  const t = await getTranslations("portal.offer");
  return (
    <Card tone="flow">
      <CardContent className="flex flex-col gap-3 pt-6">
        <p className="font-bold">{t(offer.status === "accepted" ? "accepted" : "sent")}</p>
        {offer.status === "sent" ? (
          <Button asChild size="lg">
            <AppLink href={`/o/${token}`}>
              <SquareArrowOutUpRight aria-hidden />
              {t("open")}
            </AppLink>
          </Button>
        ) : null}
      </CardContent>
    </Card>
  );
}

export async function TransferCard({ token }: { token: string }) {
  const t = await getTranslations("portal.transfer");
  return (
    <Card>
      <CardContent className="flex flex-col gap-3 pt-6 text-sm">
        <p>{t("body")}</p>
        <div className="flex gap-2">
          {(["accept", "decline"] as const).map((answer) => (
            <form method="post" key={answer}>
              <input type="hidden" name="_op" value="answerTransfer" />
              <TokenFields token={token} />
              <input type="hidden" name="answer" value={answer} />
              <Button type="submit" size="sm" variant={answer === "accept" ? "product" : "outline"}>
                {t(answer)}
              </Button>
            </form>
          ))}
        </div>
      </CardContent>
    </Card>
  );
}

export async function DocumentsCard({ card, token }: { card: Application; token: string }) {
  const t = await getTranslations("portal.documents");
  const d = await getTranslations("documents.status");
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">{t("title")}</CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-3 text-sm">
        <ul className="flex flex-col gap-1">
          {card.documents.flatMap((request) =>
            request.items.map((item) => (
              <li key={`${request.request_id}-${item.doc_type}`} className="flex justify-between gap-3">
                <span>{item.label}</span>
                <span className="text-muted">{d.has(item.status) ? d(item.status) : item.status}</span>
              </li>
            )),
          )}
        </ul>
        <Button asChild variant="product">
          <AppLink href={`/d/${token}`}>
            <SquareArrowOutUpRight aria-hidden />
            {t("open")}
          </AppLink>
        </Button>
      </CardContent>
    </Card>
  );
}

/** "Fix my answer" for an application the rules did not let through (once). */
export async function FixCard({ token }: { token: string }) {
  const t = await getTranslations("portal.fix");
  return (
    <Card>
      <CardContent className="flex flex-col gap-3 pt-6 text-sm">
        <p>{t("prompt")}</p>
        <Button asChild variant="outline" className="self-start">
          <AppLink href={`/me/${token}/fix`}>
            <SquareArrowOutUpRight aria-hidden />
            {t("action")}
          </AppLink>
        </Button>
      </CardContent>
    </Card>
  );
}

export async function ReviewCard({ card, token }: { card: Application; token: string }) {
  const t = await getTranslations("portal.review");
  const f = formatter(await getLocale());
  return (
    <Card>
      <CardContent className="flex flex-col gap-3 pt-6 text-sm">
        {card.review?.status === "open" ? <p>{t("open", { due: f.date(card.review.due_at) })}</p> : null}
        {card.review?.answer ? (
          <p>
            <span className="font-medium">{t("answer")}</span> {card.review.answer}
          </p>
        ) : null}
        {card.actions.human_review ? (
          <details>
            <summary className="cursor-pointer font-medium">{t("ask")}</summary>
            <form method="post" className="mt-3 flex flex-col gap-3">
              <input type="hidden" name="_op" value="requestReview" />
              <TokenFields token={token} />
              <Field label={t("reason")} hint={t("reasonHint")} optional>
                <Textarea name="reason" maxLength={500} rows={3} />
              </Field>
              <Button type="submit" variant="outline">
                <Send aria-hidden />
                {t("send")}
              </Button>
            </form>
          </details>
        ) : null}
      </CardContent>
    </Card>
  );
}

export async function PoolCard({ pool, token }: { pool: { opt_in: boolean; until: string | null }; token: string }) {
  const t = await getTranslations("portal.pool");
  const f = formatter(await getLocale());
  return (
    <Card tone="sunken">
      <CardContent className="flex flex-col gap-3 pt-6 text-sm">
        <p>{pool.opt_in ? t("on", { until: f.date(pool.until) }) : t("off")}</p>
        <form method="post">
          <input type="hidden" name="_op" value="setPool" />
          <TokenFields token={token} />
          <input type="hidden" name="opt_in" value={pool.opt_in ? "false" : "true"} />
          <Button type="submit" size="sm" variant="outline">
            {pool.opt_in ? t("stop") : t("start")}
          </Button>
        </form>
      </CardContent>
    </Card>
  );
}

export async function WithdrawCard({ token }: { token: string }) {
  const t = await getTranslations("portal.withdraw");
  return (
    <details className="rounded-card border border-line p-4 text-sm">
      <summary className="cursor-pointer text-muted">{t("title")}</summary>
      <form method="post" className="mt-3 flex flex-col gap-3">
        <input type="hidden" name="_op" value="withdraw" />
        <TokenFields token={token} />
        <p>{t("body")}</p>
        <Field label={t("reason")} optional>
          <Textarea name="reason" maxLength={500} rows={2} />
        </Field>
        <Button type="submit" variant="danger">
          <Check aria-hidden />
          {t("confirm")}
        </Button>
      </form>
    </details>
  );
}

export async function OtherApplications({ cards }: { cards: Application[] }) {
  if (cards.length === 0) return null;
  const t = await getTranslations("portal");
  return (
    <section className="flex flex-col gap-2">
      <h2 className="text-sm font-bold text-muted">
        <Briefcase aria-hidden className="me-2 inline-block size-4 shrink-0 align-[-0.15em] text-muted" />
        {t("others")}
      </h2>
      <ul className="flex flex-col gap-2">
        {await Promise.all(
          cards.map(async (c) => (
            <li
              key={c.application_id}
              className="flex items-center justify-between gap-3 rounded-control bg-sunken p-3 text-sm"
            >
              <span>{c.title}</span>
              <Badge tone={TONE[c.status] ?? "neutral"}>{await statusLabel(c.status, c.status_label)}</Badge>
            </li>
          )),
        )}
      </ul>
    </section>
  );
}
