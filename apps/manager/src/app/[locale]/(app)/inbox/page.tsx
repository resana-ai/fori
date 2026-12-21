import { PanelHeader } from "@/components/hiring-scene";
import { AiTag } from "@resana/ui/ai";
import { Badge } from "@resana/ui/badge";
import { Card } from "@resana/ui/card";
import { EmptyState } from "@resana/ui/empty-state";
import { PageHeader } from "@resana/ui/page-header";
import { SkeletonCards } from "@resana/ui/skeleton";
import { getLocale, getTranslations, setRequestLocale } from "next-intl/server";
import { Suspense } from "react";
import { AppLink } from "@/components/app-link";
import { FilterBar } from "@/components/filter-bar";
import { PageSort } from "@/components/page-ai";
import { DirectoryRecovery, Pager } from "@/components/pager";
import { ResultBar } from "@/components/result-bar";
import { Status } from "@/components/status";
import { api } from "@/lib/api/client";
import { unwrap } from "@/lib/api/server";
import { BRAND_ID } from "@/lib/constants";
import { formatter } from "@/lib/format";
import { inboxQuery, inboxStatuses, type InboxParams } from "@/lib/inbox-query";

type Props = { params: Promise<{ locale: string }>; searchParams: Promise<InboxParams> };

interface Thread {
  id: string;
  first_name: string;
  branch: { name: string };
  status: string;
  overdue: boolean;
  preview: string;
  last_message_at: string;
}

export async function generateMetadata({ params }: Props) {
  const { locale } = await params;
  const t = await getTranslations({ locale, namespace: "inbox" });
  return { title: t("title") };
}

async function Threads({ search }: { search: Promise<InboxParams> }) {
  const t = await getTranslations("inbox");
  const s = await getTranslations("status");
  const f = formatter(await getLocale());
  const fa = f.locale === "fa";
  const choice = inboxQuery(await search);
  if (choice.invalidFilters) {
    return <DirectoryRecovery path="/inbox" params={choice.params} fa={fa} invalidFilters />;
  }
  if (choice.invalidCursor) {
    return <DirectoryRecovery path="/inbox" params={{ ...choice.params, cursor: "invalid" }} fa={fa} />;
  }
  const response = await (await api()).GET("/v1/inbox", { params: { query: choice.query } });
  if (response.response.status === 422) {
    return <DirectoryRecovery path="/inbox" params={choice.params} fa={fa} invalidFilters />;
  }
  if (choice.params.cursor && (response.response.status === 400 || response.data?.length === 0)) {
    return <DirectoryRecovery path="/inbox" params={choice.params} fa={fa} />;
  }
  const threads = unwrap(response) as unknown as Thread[];
  const total = response.response.headers.get("X-Total-Count");
  const next = response.response.headers.get("X-Next-Cursor");
  return (
    <>
      <FilterBar
        search={t("branchSearch")}
        selects={[
          {
            name: "status",
            label: t("allStatuses"),
            options: inboxStatuses.map((value) => ({ value, label: value === "overdue" ? t("overdue") : s(value) })),
          },
        ]}
      />
      <ResultBar path="/inbox" params={choice.params} total={total === null ? null : Number(total)} fa={fa} />
      {threads.length === 0 ? (
        <Card>
          <EmptyState
            art="inbox"
            product={BRAND_ID}
            locale={f.locale}
            title={t("empty")}
            description={Object.keys(choice.params).length ? t("noMatch") : t("emptyBody")}
          />
        </Card>
      ) : (
        <PageSort
          key={choice.href()}
          locale={f.locale}
          surface="inbox"
          items={threads.filter((thread) => thread.preview).map((thread) => ({ id: thread.id, text: thread.preview }))}
          instruction="Each item is the latest message from a job applicant to a branch. Say what the applicant needs."
          options={[
            {
              value: "question",
              title: fa ? "پرسش" : "Question",
              description: "Asks about pay, hours, place or the process",
            },
            {
              value: "reschedule",
              title: fa ? "تغییر زمان" : "Wants another time",
              description: "Cannot make the interview or trial shift and asks to move it",
              tone: "warn",
            },
            {
              value: "withdrawal",
              title: fa ? "انصراف" : "Dropping out",
              description: "Says they are no longer interested or took another job",
              tone: "risk",
            },
            {
              value: "ready",
              title: fa ? "آماده" : "Ready to go",
              description: "Confirms attendance or says they are ready to start",
              tone: "good",
            },
            { value: "other", title: fa ? "چیزهای دیگر" : "Other", description: "Anything else" },
          ]}
        >
          <Card>
            <ul className="divide-y divide-line">
              {threads.map((thread) => (
                <li key={thread.id}>
                  <AppLink
                    href={choice.href(thread.id)}
                    className="flex flex-wrap items-center gap-3 p-4 hover:bg-surface-2"
                  >
                    <div className="min-w-0 flex-1">
                      <p className="font-medium">
                        {thread.first_name} <span className="text-sm text-muted">· {thread.branch.name}</span>
                      </p>
                      <p className="truncate text-sm text-muted">{thread.preview}</p>
                    </div>
                    <AiTag id={thread.id} />
                    {thread.overdue ? <Badge tone="danger">{t("overdue")}</Badge> : null}
                    <Status value={thread.status} />
                    <span className="text-xs text-muted">{f.dateTime(thread.last_message_at)}</span>
                  </AppLink>
                </li>
              ))}
            </ul>
          </Card>
        </PageSort>
      )}
      <Pager path="/inbox" params={choice.params} next={next} />
    </>
  );
}

export default async function InboxPage({ params, searchParams }: Props) {
  const { locale } = await params;
  setRequestLocale(locale);
  const t = await getTranslations("inbox");
  return (
    <>
      <PanelHeader compact initial={1}>
        <PageHeader title={t("title")} description={t("description")} />
      </PanelHeader>
      <Suspense fallback={<SkeletonCards count={2} label={t("loading")} />}>
        <Threads search={searchParams} />
      </Suspense>
    </>
  );
}
