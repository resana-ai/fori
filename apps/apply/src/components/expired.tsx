import { PageTitle } from "@resana/ui/page-art";
import { Button } from "@resana/ui/button";
import { Card, CardContent } from "@resana/ui/card";
import { SquareArrowOutUpRight } from "lucide-react";
import { getTranslations } from "next-intl/server";
import { AppLink } from "@/components/app-link";

/** A link that no longer works (expired, used, or a seat that was not held any more). */
export async function Expired({ code }: { code: string }) {
  const t = await getTranslations("expired");
  const kind = code === "hold_expired" ? "hold" : code === "rate_limited" ? "busy" : "link";
  return (
    <Card>
      <CardContent className="flex flex-col gap-3 pt-6">
        <PageTitle className="text-lg font-bold" device="lock">
          {t(`${kind}.title`)}
        </PageTitle>
        <p className="text-sm text-muted">{t(`${kind}.body`)}</p>
        <Button asChild variant="outline">
          <AppLink href="/#link">
            <SquareArrowOutUpRight aria-hidden />
            {t("newLink")}
          </AppLink>
        </Button>
      </CardContent>
    </Card>
  );
}

/** Hidden fields every token form sends: the link's token and a fresh idempotency key. */
export function TokenFields({ token }: { token: string }) {
  return (
    <>
      <input type="hidden" name="token" value={token} />
      <input type="hidden" name="_idem" value={crypto.randomUUID()} />
    </>
  );
}
