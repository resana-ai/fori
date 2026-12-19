import { PageTitle } from "@resana/ui/page-art";
import { Alert } from "@resana/ui/alert";
import { Button } from "@resana/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@resana/ui/card";
import { CalendarClock, CalendarPlus, Check, Undo2, X } from "lucide-react";
import { getTranslations, setRequestLocale } from "next-intl/server";
import { AppLink } from "@/components/app-link";
import { Expired, TokenFields } from "@/components/expired";
import { Notice, param } from "@/components/notice";
import { api, problemCode } from "@/lib/api/client";
import { formatter } from "@/lib/format";
import type { BookingView, SlotChoice } from "@/lib/types";
import { confirmBooking, reschedule } from "../../actions";

type Props = {
  params: Promise<{ locale: string; token: string }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
};

const LIVE = ["booked", "confirmed"];

export async function generateMetadata({ params }: Props) {
  const { locale } = await params;
  const t = await getTranslations({ locale, namespace: "confirm" });
  return { title: t("title"), robots: { index: false } };
}

/** The 24-hour SMS: «coming», «not coming» (the seat goes to the waitlist) or another time. */
export default async function ConfirmPage({ params, searchParams }: Props) {
  const { locale, token } = await params;
  const f = formatter(locale);
  setRequestLocale(locale);
  const t = await getTranslations("confirm");
  const query = await searchParams;
  const client = await api();
  const { data, error } = await client.GET("/v1/public/bookings/{token}", { params: { path: { token } } });
  if (!data) return <Expired code={problemCode(error)} />;
  const booking = data as unknown as BookingView;
  const done = param(query, "done");
  const live = LIVE.includes(booking.status);
  const moving = param(query, "step") === "reschedule" && live && booking.reschedules_left > 0;
  let slots: SlotChoice[] = [];
  if (moving) {
    const free = await client.GET("/v1/public/applications/{token}/slots", {
      params: {
        path: { token },
        query: { kind: booking.slot.kind === "trial_shift" ? "trial_shift" : "group_interview" },
      },
    });
    slots = ((free.data ?? []) as unknown as SlotChoice[]).filter((s) => s.slot_id !== booking.slot.slot_id);
  }
  return (
    <section className="flex flex-col gap-4">
      <PageTitle className="text-xl font-bold" device="meeting">
        {t("title")}
      </PageTitle>
      {done ? (
        <Alert tone="success" role="status">
          {t.has(`done.${done}`) ? t(`done.${done}`) : t("done.coming")}
        </Alert>
      ) : null}
      <Notice error={param(query, "error")} />
      <Card tone={live ? "flow" : "default"}>
        <CardHeader>
          <CardTitle className="text-lg">
            <time dateTime={booking.slot.starts_at}>{f.slot(booking.slot)}</time>
          </CardTitle>
        </CardHeader>
        <CardContent className="flex flex-col gap-1 text-sm">
          <p className="font-medium">{booking.branch.name}</p>
          <p className="text-muted">{booking.branch.address_text}</p>
          {booking.branch.map_url ? (
            <a href={booking.branch.map_url} target="_blank" rel="noopener noreferrer" className="underline">
              {t("map")}
            </a>
          ) : null}
          {!live ? (
            <p className="pt-2 font-medium">
              {t.has(`state.${booking.status}`) ? t(`state.${booking.status}`) : booking.status}
            </p>
          ) : null}
        </CardContent>
      </Card>
      {moving ? (
        <Card>
          <CardHeader>
            <CardTitle className="text-base">
              <CalendarPlus aria-hidden className="me-2 inline-block size-4 shrink-0 align-[-0.15em] text-muted" />
              {t("pick")}
            </CardTitle>
          </CardHeader>
          <CardContent className="flex flex-col gap-2">
            {slots.length === 0 ? <p className="text-sm text-muted">{t("noSlots")}</p> : null}
            {slots.slice(0, 8).map((slot) => (
              <form
                key={slot.slot_id}
                action={reschedule}
                className="flex items-center justify-between gap-3 rounded-control border border-line p-3"
              >
                <TokenFields token={token} />
                <input type="hidden" name="slot_id" value={slot.slot_id} />
                <span className="flex flex-col text-sm">
                  <time dateTime={slot.starts_at} className="font-medium">
                    {f.slot(slot)}
                  </time>
                  <span className="text-muted">{slot.branch_name}</span>
                </span>
                <Button type="submit" size="sm" variant="product">
                  <CalendarClock aria-hidden />
                  {t("move")}
                </Button>
              </form>
            ))}
            <Button asChild variant="ghost">
              <AppLink href={`/c/${token}`}>
                <Undo2 aria-hidden />
                {t("back")}
              </AppLink>
            </Button>
          </CardContent>
        </Card>
      ) : live && !done ? (
        <div className="flex flex-col gap-2">
          <form action={confirmBooking}>
            <TokenFields token={token} />
            <input type="hidden" name="answer" value="coming" />
            <Button type="submit" size="lg" block>
              <Check aria-hidden />
              {t("coming")}
            </Button>
          </form>
          {booking.reschedules_left > 0 ? (
            <Button asChild variant="outline" size="lg">
              <AppLink href={`/c/${token}?step=reschedule`}>
                <CalendarClock aria-hidden />
                {t("another")}
              </AppLink>
            </Button>
          ) : null}
          <form action={confirmBooking}>
            <TokenFields token={token} />
            <input type="hidden" name="answer" value="not_coming" />
            <Button type="submit" variant="danger-ghost" block>
              <X aria-hidden />
              {t("notComing")}
            </Button>
          </form>
        </div>
      ) : null}
    </section>
  );
}
