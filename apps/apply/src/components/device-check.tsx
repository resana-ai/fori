import { PageTitle } from "@resana/ui/page-art";
import { Card, CardContent } from "@resana/ui/card";
import { getTranslations } from "next-intl/server";
import { isProblem } from "@/lib/api/client";
import { PhoneSteps } from "./phone-steps";

/** Offers and documents open only on a phone the person has proven with an SMS code. */
export async function DeviceCheck({
  error,
  token,
  back,
  step,
}: {
  error: unknown;
  token: string;
  back: string;
  step?: string;
}) {
  const t = await getTranslations("device");
  const masked = isProblem(error) && typeof error.phone_masked === "string" ? error.phone_masked : "";
  const steps = await PhoneSteps({
    step: step === "code" ? "code" : "phone",
    back,
    purpose: "device",
    deviceToken: token,
  });
  return (
    <section className="flex flex-col gap-4">
      <PageTitle className="text-xl font-bold" device="tools">
        {t("title")}
      </PageTitle>
      <p className="text-sm text-muted">{t("body", { phone: masked })}</p>
      <Card>
        <CardContent className="pt-6">{steps}</CardContent>
      </Card>
    </section>
  );
}
