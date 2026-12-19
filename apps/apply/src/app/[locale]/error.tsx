"use client";

import { House, RotateCcw } from "lucide-react";
import { Button } from "@resana/ui/button";
import { EmptyState } from "@resana/ui/empty-state";
import { useTranslations } from "next-intl";
import { AppLink } from "@/components/app-link";
import { BRAND_ID } from "@/lib/constants";

/** Errors always offer the next step (handbook §7.9). `retry` asks the server again; `reset` would only draw the same error. */
export default function ErrorPage({ error, retry }: { error: Error & { digest?: string }; retry: () => void }) {
  const t = useTranslations("errors");
  return (
    <main id="main" className="grid min-h-[70dvh] place-items-center px-4">
      <div role="alert">
        <EmptyState
          heading="h1"
          device="tools"
          product={BRAND_ID}
          title={t("genericTitle")}
          description={
            <>
              {t("genericBody")}
              {error.digest ? <bdi className="num-latin mt-1 block text-xs">{error.digest}</bdi> : null}
            </>
          }
          actions={
            <>
              <Button onClick={retry}>
                <RotateCcw aria-hidden /> {t("retry")}
              </Button>
              <Button asChild variant="outline">
                <AppLink href="/">
                  <House aria-hidden /> {t("home")}
                </AppLink>
              </Button>
            </>
          }
        />
      </div>
    </main>
  );
}
