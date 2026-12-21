import { Badge } from "@resana/ui/badge";
import { Bot, ExternalLink, ScanSearch, TriangleAlert } from "lucide-react";
import { getLocale, getTranslations } from "next-intl/server";
import { ActionButton } from "@/components/action-form";
import { Status } from "@/components/status";
import type { components } from "@/lib/api/schema";
import { formatter } from "@/lib/format";
import { readBoardApplicants } from "../actions";
import { Settling } from "./settling";

type Publication = components["schemas"]["PublicationOut"];
type Task = components["schemas"]["CompanionTaskOut"];

const OPEN = new Set(["queued", "claimed", "running", "attention"]);
const MOVING = new Set(["publishing", "removal_pending", "queued", "scheduled"]);

/** Where one opening is posted: each channel's state, the paired browser's work and the board's own pages. */
export async function BoardAds({
  publications,
  tasks,
  names,
}: {
  publications: Publication[];
  tasks: Task[];
  names: Record<string, string>;
}) {
  const t = await getTranslations("requisitions.boards");
  const f = formatter(await getLocale());
  const settling = publications.some((p) => MOVING.has(p.status)) || tasks.some((task) => OPEN.has(task.status));
  if (publications.length === 0) return <p className="text-sm text-muted">{t("none")}</p>;
  return (
    <ul className="flex flex-col divide-y divide-line">
      {settling ? <Settling /> : null}
      {publications.map((p) => {
        const label = names[p.channel] ?? p.channel;
        const open = tasks.filter((task) => task.publication_id === p.id && OPEN.has(task.status));
        const manage = p.links?.manage_url;
        const applicants = p.links?.applicants_url;
        return (
          <li key={p.id} className="flex flex-col gap-1.5 py-2.5">
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <span className="font-medium">{label}</span>
              {p.mode === "companion" ? <Badge tone="ai">{t("automatic")}</Badge> : null}
              <Status value={p.status} />
              <span className="text-xs text-muted">
                {t("counts", { views: f.number(p.views), applies: f.number(p.applies) })}
              </span>
            </div>
            {open.map((task) => {
              const code = typeof task.attention?.code === "string" ? task.attention.code : null;
              const waiting = task.status === "attention" || code !== null;
              const kind = t.has(`kinds.${task.kind}`) ? t(`kinds.${task.kind}`) : task.kind;
              const text = code
                ? t.has(`attention.${code}`)
                  ? t(`attention.${code}`, { channel: label })
                  : String(task.attention?.message ?? "")
                : task.status === "queued"
                  ? t("queued", { kind })
                  : t("working", { kind, note: task.progress ?? "" });
              return (
                <p
                  key={task.id}
                  role="status"
                  className={
                    waiting
                      ? "flex items-start gap-1.5 rounded-md bg-warning-soft px-2 py-1 text-xs text-warning-fg"
                      : "flex items-start gap-1.5 rounded-md bg-surface-2 px-2 py-1 text-xs text-muted"
                  }
                >
                  {waiting ? (
                    <TriangleAlert className="mt-px size-3.5 shrink-0" aria-hidden />
                  ) : (
                    <Bot className="mt-px size-3.5 shrink-0" aria-hidden />
                  )}
                  {text}
                </p>
              );
            })}
            {p.error ? <p className="text-xs text-danger-fg">{p.error}</p> : null}
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs">
              {p.external_url ? (
                <a
                  href={p.external_url}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 text-product-fg hover:underline"
                >
                  <ExternalLink className="size-3.5" aria-hidden />
                  {t("view")}
                </a>
              ) : null}
              {manage ? (
                <a
                  href={manage}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 text-product-fg hover:underline"
                >
                  {t("manage")}
                </a>
              ) : null}
              {applicants ? (
                <a
                  href={applicants}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 text-product-fg hover:underline"
                >
                  {t("applicants")}
                </a>
              ) : null}
              {p.mode === "companion" && p.status === "live" ? (
                <span className="text-muted">
                  {p.synced_at ? t("synced", { when: f.dateTime(p.synced_at) }) : t("neverSynced")}
                </span>
              ) : null}
              {p.mode === "companion" && p.status === "live" && applicants ? (
                <ActionButton
                  size="sm"
                  variant="outline"
                  action={readBoardApplicants}
                  fields={{ publication_id: p.id }}
                  disabled={open.some((task) => task.kind === "sync_applicants")}
                >
                  <ScanSearch aria-hidden />
                  {t("syncNow")}
                </ActionButton>
              ) : null}
            </div>
          </li>
        );
      })}
    </ul>
  );
}
