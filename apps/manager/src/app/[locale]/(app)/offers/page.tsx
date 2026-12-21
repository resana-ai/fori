import { AppLink } from "@/components/app-link";
import { Button } from "@resana/ui/button";
import { CircleCheck, Send, Users } from "lucide-react";

import { PanelHeader } from "@/components/hiring-scene";
import { Card, CardContent, CardHeader, CardTitle } from "@resana/ui/card";
import { EmptyState } from "@resana/ui/empty-state";
import { PageHeader } from "@resana/ui/page-header";
import { SkeletonCards } from "@resana/ui/skeleton";
import { Table, TBody, TD, TH, THead, TR } from "@resana/ui/table";
import { getLocale, getTranslations, setRequestLocale } from "next-intl/server";
import { Suspense } from "react";
import { ActionButton } from "@/components/action-form";
import { Status } from "@/components/status";
import { api } from "@/lib/api/client";
import { unwrap } from "@/lib/api/server";
import { BRAND_ID } from "@/lib/constants";
import { formatter } from "@/lib/format";
import { confirmStart, withdrawOffer } from "./actions";
import { SendForm } from "./send-form";

type Props = { params: Promise<{ locale: string }> };

import { readyOffers, type OfferView } from "./review";
export async function generateMetadata({ params }: Props) {
  const { locale } = await params;
  const t = await getTranslations({ locale, namespace: "offers" });
  return { title: t("title") };
}

async function Offers() {
  const t = await getTranslations("offers");
  const f = formatter(await getLocale());

  const client = await api();
  const ready = await readyOffers();
  const sent = unwrap(await client.GET("/v1/offers", { params: { query: {} } })) as unknown as OfferView[];
  const others = sent.filter((o) => o.status !== "draft");
  return (
    <div className="flex flex-col gap-6">
      <Card>
        <CardHeader>
          <CardTitle icon={false}>
            <CircleCheck aria-hidden className="me-2 inline-block size-4 shrink-0 align-[-0.15em] text-muted" />
            {t("readyTitle")}
          </CardTitle>
        </CardHeader>
        <CardContent>
          {ready.length === 0 ? (
            <EmptyState
              art="document"
              product={BRAND_ID}
              locale={f.locale}
              title={t("noneReady")}
              description={t("noneReadyBody")}
              actions={
                <Button asChild>
                  <AppLink href="/applications">
                    <Users aria-hidden /> {t("emptyAction")}
                  </AppLink>
                </Button>
              }
            />
          ) : (
            <SendForm drafts={ready} />
          )}
        </CardContent>
      </Card>
      {others.length > 0 ? (
        <Card>
          <CardHeader>
            <CardTitle icon={false}>
              <Send aria-hidden className="me-2 inline-block size-4 shrink-0 align-[-0.15em] text-muted" />
              {t("sentTitle")}
            </CardTitle>
          </CardHeader>
          <CardContent>
            <Table>
              <THead>
                <TR>
                  <TH>{t("name")}</TH>
                  <TH>{t("branch")}</TH>
                  <TH>{t("status")}</TH>
                  <TH>{t("start")}</TH>
                  <TH>
                    <span className="sr-only">{t("actions")}</span>
                  </TH>
                </TR>
              </THead>
              <TBody>
                {others.map((o) => (
                  <TR key={o.id}>
                    <TD mobileLabel={t("name")} className="font-medium">
                      {o.applicant?.first_name}
                    </TD>
                    <TD mobileLabel={t("branch")}>{o.branch.name}</TD>
                    <TD mobileLabel={t("status")}>
                      <Status value={o.status} />
                    </TD>
                    <TD mobileLabel={t("start")}>{f.date(o.start_date)}</TD>
                    <TD mobileLabel={null}>
                      <div className="flex flex-wrap justify-end gap-2">
                        {o.status === "sent" ? (
                          <ActionButton size="sm" variant="ghost" action={withdrawOffer} fields={{ offer_id: o.id }}>
                            {t("withdraw")}
                          </ActionButton>
                        ) : null}
                        {o.status === "accepted" && o.start_status === "pending" ? (
                          <>
                            <ActionButton size="sm" action={confirmStart} fields={{ offer_id: o.id, started: "yes" }}>
                              {t("started")}
                            </ActionButton>
                            <ActionButton
                              size="sm"
                              variant="outline"
                              action={confirmStart}
                              fields={{ offer_id: o.id, started: "no" }}
                            >
                              {t("noStart")}
                            </ActionButton>
                          </>
                        ) : null}
                      </div>
                    </TD>
                  </TR>
                ))}
              </TBody>
            </Table>
          </CardContent>
        </Card>
      ) : null}
    </div>
  );
}

export default async function OffersPage({ params }: Props) {
  const { locale } = await params;
  setRequestLocale(locale);
  const t = await getTranslations("offers");
  return (
    <>
      <PanelHeader compact initial={2} review="offer_checks">
        <PageHeader title={t("title")} description={t("description")} />
      </PanelHeader>
      <Suspense fallback={<SkeletonCards count={2} label={t("loading")} />}>
        <Offers />
      </Suspense>
    </>
  );
}
