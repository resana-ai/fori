import { Button } from "@resana/ui/button";
import { Field } from "@resana/ui/field";
import { Input } from "@resana/ui/input";
import { KeyRound, Send } from "lucide-react";
import { cookies } from "next/headers";
import { getLocale, getTranslations } from "next-intl/server";
import { sendCode, verifyCode } from "@/app/[locale]/(public)/actions";
import { AppLink } from "@/components/app-link";
import { pendingCode } from "@/lib/apply-session";
import { OTP_COOKIE } from "@/lib/constants";
import { formatter } from "@/lib/format";

/** The offer and upload pages keep the existing React device verification forms. */
export async function PhoneSteps({
  step,
  back,
  purpose,
  deviceToken,
}: {
  step: "phone" | "code";
  back: string;
  purpose: "device";
  deviceToken: string;
}) {
  const t = await getTranslations("phone");
  if (step === "code") {
    const pending = pendingCode((await cookies()).get(OTP_COOKIE)?.value);
    return (
      <form action={verifyCode} className="flex flex-col gap-4">
        <input type="hidden" name="back" value={back} />
        <input type="hidden" name="purpose" value={purpose} />
        {deviceToken ? <input type="hidden" name="device_token" value={deviceToken} /> : null}
        <input type="hidden" name="_idem" value={crypto.randomUUID()} />
        <p className="text-sm text-muted">
          {t("sentTo", {
            to: formatter(await getLocale()).digits(pending.to ?? ""),
          })}
        </p>
        <Field label={t("code")} hint={t("codeHint")} required>
          <Input
            name="code"
            inputMode="numeric"
            autoComplete="one-time-code"
            pattern="[0-9۰-۹٠-٩]{4,8}"
            required
            ltr
            className="text-center text-2xl tracking-[0.5em]"
          />
        </Field>
        <Button type="submit" size="lg">
          <KeyRound aria-hidden />
          {t("verify")}
        </Button>
        <AppLink href={back} className="text-center text-sm text-muted underline">
          {t("again")}
        </AppLink>
      </form>
    );
  }
  return (
    <form action={sendCode} className="flex flex-col gap-4">
      <input type="hidden" name="back" value={back} />
      <input type="hidden" name="purpose" value={purpose} />
      <Field label={t("phone")} hint={t("phoneHint")} required>
        <Input
          name="phone"
          type="tel"
          inputMode="tel"
          autoComplete="tel"
          placeholder={(await getLocale()) === "fa" ? "۰۹۱۲ ۱۲۳ ۴۵۶۷" : "0912 123 4567"}
          required
          ltr
        />
      </Field>
      <Button type="submit" size="lg">
        <Send aria-hidden />
        {t("send")}
      </Button>
      <p className="text-xs text-muted">{t("noMoney")}</p>
    </form>
  );
}
