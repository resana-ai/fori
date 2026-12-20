import { Alert } from "@resana/ui/alert";
import { Card, CardContent } from "@resana/ui/card";
import { PageHeader } from "@resana/ui/page-header";
import { SkeletonCards } from "@resana/ui/skeleton";
import { getLocale, getTranslations, setRequestLocale } from "next-intl/server";
import { Suspense } from "react";
import { ActionButton } from "@/components/action-form";
import { AppLink } from "@/components/app-link";
import { RequestValues } from "@/components/request-values";
import { Status } from "@/components/status";
import { api } from "@/lib/api/client";
import { unwrap } from "@/lib/api/server";
import { formatter } from "@/lib/format";
import { readyOffers } from "../../offers/review";
import { SendForm } from "../../offers/send-form";
import { approveRequest, rejectRequest } from "../actions";
import { ReviewProgress } from "../review-progress";

type Props = { params: Promise<{ locale: string; id: string }> };

export async function generateMetadata({ params }: Props) {
  const { locale } = await params;
  const t = await getTranslations({ locale, namespace: "agentActions" });
  return { title: t("title") };
}

async function Request({ id }: { id: string }) {
  const t = await getTranslations("agentActions");
  const f = formatter(await getLocale());
  const item = unwrap(
    await (await api()).GET("/v1/agent-actions/{action_id}", { params: { path: { action_id: id } } }),
  );
  const { values, page, branch_ids: _, ...facts } = item.summary as Record<string, unknown>;
  const name = t.has(`tool.${item.tool}`) ? t(`tool.${item.tool}`) : item.tool;
  const open = item.status === "pending";
  const why = item.error?.detail ?? item.error?.title;
  const isOffer = item.tool === "send_offer";
  const dual = item.approvals_required === 2;
  const count = dual ? (item.approvals_received ?? 0) : undefined;
  const first = count === 0;
  const eligible = !dual || !!item.review_eligible;
  const mayApprove = eligible && !item.approved_by_me;
  const drafts =
    open && mayApprove && isOffer && typeof facts.batch_id === "string"
      ? await readyOffers(undefined, facts.batch_id)
      : [];
  const visible = isOffer ? { count: facts.count } : ((values as Record<string, unknown> | undefined) ?? facts);
  return (
    <Card>
      <CardContent className="space-y-5 pt-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-lg font-medium">{name}</h2>
          <Status value={item.status} />
        </div>
        <RequestValues values={visible} />
        <p className="text-sm text-muted">
          {open ? t("expires") : t("decided")}: {f.dateTime(open ? item.expires_at : item.decided_at)}
        </p>
        {why ? (
          <Alert tone="danger" title={t("notDone")}>
            {String(why)}
          </Alert>
        ) : null}
        {open ? (
          <>
            {dual ? (
              <ReviewProgress count={count ?? 0} mine={!!item.approved_by_me} eligible={eligible} />
            ) : (
              <Alert tone="info">{t("nothingYet")}</Alert>
            )}
            {mayApprove && isOffer ? (
              drafts.length && drafts.length === facts.count ? (
                <SendForm requestId={item.action_id} drafts={drafts} expectedApprovals={count} />
              ) : (
                <p role="status">{t("reviewUnavailable")}</p>
              )
            ) : null}
            <div className="flex flex-wrap gap-2">
              {mayApprove && !isOffer ? (
                <ActionButton
                  action={approveRequest}
                  key={count ?? "single"}
                  fields={{ action_id: item.action_id, ...(dual ? { expected_approvals: String(count) } : {}) }}
                  confirm={{
                    title: t(first ? "firstTitle" : "confirmTitle"),
                    description: t(first ? "firstHelp" : "confirmBody"),
                    label: t(first ? "firstButton" : "approve"),
                  }}
                >
                  {t(first ? "firstButton" : "approve")}
                </ActionButton>
              ) : null}
              {eligible ? (
                <ActionButton variant="ghost" action={rejectRequest} fields={{ action_id: item.action_id }}>
                  {t("reject")}
                </ActionButton>
              ) : null}
            </div>
          </>
        ) : null}
        <div className="flex flex-wrap gap-4 text-sm">
          {typeof page === "string" && page.startsWith("/") ? <AppLink href={page}>{t("openPage")}</AppLink> : null}
          <AppLink href="/agent-actions">{t("back")}</AppLink>
        </div>
      </CardContent>
    </Card>
  );
}

export default async function AgentActionPage({ params }: Props) {
  const { locale, id } = await params;
  setRequestLocale(locale);
  const t = await getTranslations("agentActions");
  return (
    <>
      <PageHeader title={t("title")} description={t("description")} />
      <Suspense fallback={<SkeletonCards count={1} label={t("loading")} />}>
        <Request id={id} />
      </Suspense>
    </>
  );
}
