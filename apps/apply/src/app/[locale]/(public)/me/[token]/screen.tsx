/** @jsxImportSource hono/jsx */
"use no memo";
import { PageTitle } from "@/mobile/parts";
import { getLocale, getTranslations, setRequestLocale } from "next-intl/server";
import { Expired } from "@/mobile/expired";
import { Notice, param } from "@/mobile/notice";
import { api, problemCode } from "@/lib/api/client";
import { bookingState } from "@/lib/booking";
import { formatter } from "@/lib/format";
import type { Portal } from "@/lib/types";
import {
  BookingCard,
  DocumentsCard,
  FixCard,
  OfferCard,
  OtherApplications,
  PoolCard,
  ReviewCard,
  SlotsCard,
  StatusCard,
  TransferCard,
  WaitlistCard,
  WithdrawCard,
} from "./sections";

type Props = {
  params: Promise<{ locale: string; token: string }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
};

/** «My application»: the magic link from the SMS (30 days); everything the person can do. */
export default async function PortalPage({ params, searchParams }: Props) {
  const { locale, token } = await params;
  setRequestLocale(locale);
  const t = await getTranslations("portal");
  const query = await searchParams;
  const { data, error } = await (await api()).GET("/v1/public/me/{token}", { params: { path: { token } } });
  if (!data) return <Expired code={problemCode(error)} />;
  const portal = data as unknown as Portal;
  const card = portal.applications.find((a) => a.application_id === portal.current_application_id);
  const state = bookingState(card?.booking, param(query, "notice"), param(query, "error"), new Date().getTime());
  const active = state.receipt || state.held;
  return (
    <div className="flex flex-col gap-4">
      <header className="flex flex-col gap-1">
        <PageTitle className="text-2xl font-bold" device="path">
          {portal.first_name ? t("hello", { name: portal.first_name }) : t("title")}
        </PageTitle>
        <p className="text-sm text-muted" dir="ltr">
          {formatter(await getLocale()).digits(portal.phone_masked)}
        </p>
      </header>
      <Notice notice={state.notice} error={state.error} />
      {card ? (
        <>
          <StatusCard card={card} />
          {active && card.booking ? <BookingCard booking={card.booking} token={token} /> : null}
          {card.actions.book && !active ? (
            <SlotsCard card={card} token={token} alternatives={state.alternatives} />
          ) : null}
          {card.actions.fix_answers && card.fix ? <FixCard token={token} /> : null}
          {card.offer ? <OfferCard offer={card.offer} token={token} /> : null}
          {card.transfer_offer ? <TransferCard token={token} /> : null}
          {card.waitlist.length > 0 ? <WaitlistCard card={card} token={token} /> : null}
          {card.documents.length > 0 ? <DocumentsCard card={card} token={token} /> : null}
          {card.review || card.actions.human_review ? <ReviewCard card={card} token={token} /> : null}
          <PoolCard pool={portal.pool} token={token} />
          {card.actions.withdraw ? <WithdrawCard token={token} /> : null}
        </>
      ) : null}
      <OtherApplications cards={portal.applications.filter((a) => a !== card)} />
    </div>
  );
}
