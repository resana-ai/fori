import { Card } from "@resana/ui/card";
import { EmptyState } from "@resana/ui/empty-state";
import { PageHeader } from "@resana/ui/page-header";
import { SectionTitle } from "@resana/ui/section-title";
import { SkeletonCards } from "@resana/ui/skeleton";
import { getLocale, getTranslations, setRequestLocale } from "next-intl/server";
import { Suspense } from "react";
import { AppLink } from "@/components/app-link";
import { Status } from "@/components/status";
import { api } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";
import { unwrap } from "@/lib/api/server";
import { BRAND_ID } from "@/lib/constants";
import { formatter } from "@/lib/format";
import { ReviewProgress } from "./review-progress";

type Props = { params: Promise<{ locale: string }> };

export async function generateMetadata({ params }: Props) {
  const { locale } = await params;
  const t = await getTranslations({ locale, namespace: "agentActions" });
  return { title: t("title") };
}

async function Rows({ items }: { items: components["schemas"]["AgentActionOut"][] }) {
  const t = await getTranslations("agentActions");
  const f = formatter(await getLocale());
  return (
    <Card>
      <ul className="divide-y divide-line">
        {items.map((item) => (
          <li key={item.action_id} className="flex flex-wrap items-center gap-3 p-4">
            <div className="min-w-0 flex-1">
              <AppLink
                href={`/agent-actions/${item.action_id}`}
                className="font-medium underline-offset-4 hover:underline"
              >
                {t.has(`tool.${item.tool}`) ? t(`tool.${item.tool}`) : item.tool}
              </AppLink>
              <p className="text-sm text-muted">
                {item.status === "pending" ? t("expires") : t("asked")}:{" "}
                {f.dateTime(item.status === "pending" ? item.expires_at : item.requested_at)}
              </p>
              {item.status === "pending" && item.approvals_required === 2 ? (
                <ReviewProgress
                  count={item.approvals_received ?? 0}
                  mine={!!item.approved_by_me}
                  eligible={!!item.review_eligible}
                  compact
                />
              ) : null}
            </div>
            <Status value={item.status} />
          </li>
        ))}
      </ul>
    </Card>
  );
}

async function Requests() {
  const t = await getTranslations("agentActions");
  const client = await api();
  const [waiting, done, failed, rejected] = await Promise.all(
    (["pending", "executed", "failed", "rejected"] as const).map((status) =>
      client.GET("/v1/agent-actions", { params: { query: { status, limit: 20 } } }),
    ),
  );
  const open = unwrap(waiting!).items;
  const past = [done!, failed!, rejected!]
    .flatMap((result) => unwrap(result).items)
    .sort((a, b) => b.requested_at.localeCompare(a.requested_at))
    .slice(0, 20);
  return (
    <div className="space-y-6">
      {open.length ? (
        <Rows items={open} />
      ) : (
        <Card>
          <EmptyState
            art="inbox"
            product={BRAND_ID}
            locale={(await getLocale()) === "en" ? "en" : "fa"}
            title={t("empty")}
            description={t("emptyBody")}
          />
        </Card>
      )}
      {past.length ? (
        <section className="space-y-3">
          <SectionTitle className="font-medium">{t("past")}</SectionTitle>
          <Rows items={past} />
        </section>
      ) : null}
    </div>
  );
}

export default async function AgentActionsPage({ params }: Props) {
  const { locale } = await params;
  setRequestLocale(locale);
  const t = await getTranslations("agentActions");
  return (
    <>
      <PageHeader title={t("title")} description={t("description")} />
      <Suspense fallback={<SkeletonCards count={2} label={t("loading")} />}>
        <Requests />
      </Suspense>
    </>
  );
}
