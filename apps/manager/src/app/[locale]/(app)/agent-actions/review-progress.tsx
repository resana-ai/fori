import { UsersRound } from "lucide-react";
import { useTranslations } from "next-intl";

export function ReviewProgress({
  count,
  mine,
  eligible,
  compact = false,
}: {
  count: number;
  mine: boolean;
  eligible: boolean;
  compact?: boolean;
}) {
  const t = useTranslations("agentActions");
  const detail = !eligible ? "reviewAdmins" : mine ? "recorded" : count === 0 ? "firstHelp" : "finalHelp";
  return (
    <div className={compact ? "mt-2 text-sm" : "space-y-2 rounded-xl border border-line p-4 text-sm"} role="status">
      <p className="flex flex-wrap items-center gap-2 font-medium">
        <UsersRound aria-hidden className="size-4 shrink-0" />
        {t("reviewCount", { count })}
      </p>
      {!compact && (
        <>
          <p>{t(detail)}</p>
          <p className="text-pretty text-muted">{t("localOnly")}</p>
        </>
      )}
    </div>
  );
}
