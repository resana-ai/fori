"use client";

import { Alert } from "@resana/ui/alert";
import { useTranslations } from "next-intl";

/** While Fori is uninstalled for the organisation in Resana, Core refuses Fori for it: channels and
 *  queued texts wait, and an owner or admin installs Fori again in Resana. */
export function InstallNotice({ installed }: { installed: boolean }) {
  const t = useTranslations("shell");
  if (installed) return null;
  return (
    <Alert tone="warning" title={t("notInstalledTitle")} className="mb-4">
      {t("notInstalledBody")}
    </Alert>
  );
}
