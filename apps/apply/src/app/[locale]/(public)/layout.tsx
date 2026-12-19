import { PublicShell } from "@resana/ui/app-shell";
import { ThemeToggle } from "@resana/ui/theme";
import { getTranslations, setRequestLocale } from "next-intl/server";
import { type ReactNode, Suspense } from "react";
import { AppLink } from "@/components/app-link";
import { Brand } from "@/components/brand";
import { Language } from "@/components/language";

/** Phone-first, light pages people open from an ad, a poster or an SMS. */
export default async function PublicLayout({
  children,
  params,
}: {
  children: ReactNode;
  params: Promise<{ locale: string }>;
}) {
  const { locale } = await params;
  setRequestLocale(locale);
  const t = await getTranslations("public");
  return (
    <PublicShell
      width="sm"
      header={
        <>
          <AppLink href="/" className="flex min-w-0 items-center gap-2">
            <Brand />
          </AppLink>
          <div className="applicant-controls flex items-center gap-1">
            <ThemeToggle />
            <Suspense fallback={null}>
              <Language />
            </Suspense>
          </div>
        </>
      }
      footer={t("footer")}
    >
      {/* Keep private invitation parameters off the public home links. */}
      <div data-slot="applicant-fallback">
        <noscript>
          <p className="text-sm leading-6 text-muted">{t("scriptHelp")}</p>
          <div className="mb-3 flex flex-wrap gap-x-5 text-sm">
            {[locale, locale === "fa" ? "en" : "fa"].map((lang) => (
              <a
                key={lang}
                href={lang === "fa" ? "/" : "/en"}
                hrefLang={lang}
                lang={lang}
                dir={lang === "fa" ? "rtl" : "ltr"}
                className="inline-flex min-h-11 items-center underline"
              >
                {lang === "fa" ? "صفحهٔ اصلی فارسی" : "Home in English"}
              </a>
            ))}
          </div>
        </noscript>
      </div>
      {children}
    </PublicShell>
  );
}
