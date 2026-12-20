/** @jsxImportSource hono/jsx */
"use no memo";
import { Button, Field, Input, AppLink } from "@/mobile/parts";
import { KeyRound, Send } from "@/mobile/icons";
import { cookies } from "next/headers";
import { getLocale, getTranslations } from "next-intl/server";
import { pendingCode } from "@/lib/apply-session";
import { OTP_COOKIE } from "@/lib/constants";
import { formatter } from "@/lib/format";

/** Phone number, then the SMS code — plain forms that work without JavaScript. */
export async function PhoneSteps({
  step,
  back,
  purpose = "apply",
}: {
  step: "phone" | "code";
  back: string;
  purpose?: "apply" | "portal";
}) {
  const t = await getTranslations("phone");
  if (step === "code") {
    const pending = pendingCode((await cookies()).get(OTP_COOKIE)?.value);
    return (
      <form method="post" className="flex flex-col gap-4">
        <input type="hidden" name="_op" value="verifyCode" />
        <input type="hidden" name="back" value={back} />
        <input type="hidden" name="purpose" value={purpose} />
        <input type="hidden" name="_idem" value={crypto.randomUUID()} />
        <p className="text-sm text-muted">
          {t("sentTo", {
            to: formatter(await getLocale()).digits(pending.to ?? ""),
          })}
        </p>
        <Field icon="code" label={t("code")} hint={t("codeHint")} required>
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
    <form method="post" className="flex flex-col gap-4">
      <input type="hidden" name="_op" value="sendCode" />
      <input type="hidden" name="back" value={back} />
      <input type="hidden" name="purpose" value={purpose} />
      <Field icon="phone" label={t("phone")} hint={t("phoneHint")} required>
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
      {purpose === "apply" ? (
        <label className="flex min-h-11 items-center gap-3 text-sm">
          <input type="checkbox" name="continue_sms" className="size-5 shrink-0 accent-[var(--color-product)]" />
          <span>{t("continueSms")}</span>
        </label>
      ) : null}
      <Button type="submit" size="lg">
        <Send aria-hidden />
        {t("send")}
      </Button>
      <p className="text-xs text-muted">{t("noMoney")}</p>
    </form>
  );
}
