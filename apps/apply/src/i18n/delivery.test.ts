import { createTranslator } from "next-intl";
import { expect, it } from "vitest";
import en from "./messages/en.json";
import fa from "./messages/fa.json";

it.each([
  { locale: "en", messages: en, save: /save.*link/i, pending: /queued/i, conditional: /^If / },
  { locale: "fa", messages: fa, save: /پیوند.*نگه دارید/, pending: /صف ارسال/, conditional: /^اگر / },
])("distinguishes a saved action from delivery in $locale", ({ locale, messages, save, pending, conditional }) => {
  const t = createTranslator({ locale, messages });
  expect(t("notices.applied")).toMatch(save);
  expect(t("notices.link_sent")).toMatch(conditional);
  for (const message of [
    t("notices.applied"),
    t("notices.link_sent"),
    t("waitlist.accepted"),
    t("confirm.done.rescheduled"),
  ]) {
    expect(message).toMatch(pending);
    expect(message).not.toMatch(/we.ve texted|on its way|پیامک (شد|کردیم)|ارسال شد/i);
  }
});
