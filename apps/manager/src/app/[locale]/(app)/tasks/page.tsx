import { PanelHeader } from "@/components/hiring-scene";
import { Badge } from "@resana/ui/badge";
import { Card } from "@resana/ui/card";
import { EmptyState } from "@resana/ui/empty-state";
import { PageHeader } from "@resana/ui/page-header";
import { SkeletonCards } from "@resana/ui/skeleton";
import { getLocale, getTranslations, setRequestLocale } from "next-intl/server";
import { Suspense } from "react";
import { ActionButton } from "@/components/action-form";
import { api } from "@/lib/api/client";
import { unwrap } from "@/lib/api/server";
import { BRAND_ID } from "@/lib/constants";
import { formatter } from "@/lib/format";
import { completeTask, snoozeTask } from "./actions";

type Props = { params: Promise<{ locale: string }> };

export async function generateMetadata({ params }: Props) {
  const { locale } = await params;
  const t = await getTranslations({ locale, namespace: "tasks" });
  return { title: t("title") };
}

async function Tasks() {
  const t = await getTranslations("tasks");
  const f = formatter(await getLocale());
  const tasks = unwrap(await (await api()).GET("/v1/tasks"));
  if (tasks.length === 0) {
    return (
      <Card>
        <EmptyState art="inbox" product={BRAND_ID} locale={f.locale} title={t("empty")} description={t("emptyBody")} />
      </Card>
    );
  }
  return (
    <Card>
      <ul className="divide-y divide-line">
        {tasks.map((task) => (
          <li key={task.id} className="flex flex-wrap items-center gap-3 p-4">
            <div className="min-w-0 flex-1">
              <p className="font-medium">{task.title}</p>
              <p className="text-sm text-muted">
                {t.has(`kinds.${task.kind}`) ? t(`kinds.${task.kind}`) : task.kind} · {t("due")}:{" "}
                {f.dateTime(task.due_at)}
              </p>
            </div>
            {task.overdue ? <Badge tone="danger">{t("overdue")}</Badge> : null}
            <ActionButton size="sm" action={completeTask} fields={{ task_id: task.id }}>
              {t("complete")}
            </ActionButton>
            <ActionButton size="sm" variant="ghost" action={snoozeTask} fields={{ task_id: task.id }}>
              {t("snooze")}
            </ActionButton>
          </li>
        ))}
      </ul>
    </Card>
  );
}

export default async function TasksPage({ params }: Props) {
  const { locale } = await params;
  setRequestLocale(locale);
  const t = await getTranslations("tasks");
  return (
    <>
      <PanelHeader compact initial={2} review="pipeline_insights">
        <PageHeader title={t("title")} description={t("description")} />
      </PanelHeader>
      <Suspense fallback={<SkeletonCards count={2} label={t("loading")} />}>
        <Tasks />
      </Suspense>
    </>
  );
}
