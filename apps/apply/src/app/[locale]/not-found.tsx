import { Button } from "@resana/ui/button";
import { EmptyState } from "@resana/ui/empty-state";
import { Undo2 } from "lucide-react";
import { getTranslations } from "next-intl/server";
import { AppLink } from "@/components/app-link";
import { BRAND_ID } from "@/lib/constants";

export default async function NotFound() {
  const t = await getTranslations("errors");
  return (
    <main id="main" className="grid min-h-dvh place-items-center px-4">
      <EmptyState
        heading="h1"
        product={BRAND_ID}
        title={t("notFoundTitle")}
        description={t("notFoundBody")}
        actions={
          <Button asChild variant="outline">
            <AppLink href="/">
              <Undo2 aria-hidden />
              {t("home")}
            </AppLink>
          </Button>
        }
      />
    </main>
  );
}
