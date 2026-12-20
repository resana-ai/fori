import { LoadingScreen } from "@resana/ui/loading";
import { headers } from "next/headers";
import { redirect } from "next/navigation";
import { directoryReview } from "@/lib/copilot-launcher";
import { getLocale, getTranslations, setRequestLocale } from "next-intl/server";
import { type ReactNode, Suspense } from "react";
import { Brand } from "@/components/brand";
import { CompanyTheme } from "@/components/company-theme";
import { Shell } from "@/components/shell";
import { copilotDock, copilotUrl, legacyCore } from "@/lib/copilot";
import { copilotOwner } from "@/lib/copilot-owner";
import { noticesUrl } from "@/lib/notices";
import { ReadCooldown } from "@/components/read-cooldown";
import { getMe, ProfileCooldown } from "@/lib/session";

async function SignedIn({ children }: { children: ReactNode }) {
  const me = await getMe().catch((error: unknown) => {
    if (error instanceof ProfileCooldown) return error;
    throw error;
  });
  if (me instanceof ProfileCooldown) {
    return (
      <main className="grid min-h-svh content-center px-4 py-6" aria-labelledby="read-cooldown-title">
        <div className="flex items-center justify-center gap-2.5">
          <Brand />
        </div>
        <ReadCooldown fa={(await getLocale()) === "fa"} retryAfter={me.retryAfter} />
      </main>
    );
  }
  if (!me) {
    const from = (await headers()).get("x-resana-return-to");
    const fallback = (await getLocale()) === "en" ? "/en/dashboard" : "/dashboard";
    redirect("/api/auth/login?returnTo=" + encodeURIComponent(from || fallback));
  }
  const org = me.orgs.find((o) => o.id === me.org_id);
  const base = process.env.RESANA_HIRE_COPILOT_URL ?? process.env.RESANA_COPILOT_URL;
  const review = directoryReview(base, org?.id, (await getLocale()) === "fa" ? "fa" : "en");
  return (
    <>
      {legacyCore() ? <CompanyTheme orgId={me.org_id} /> : null}
      <Shell
        conversationKey={copilotOwner(me)}
        brand={<Brand org={org?.name} />}
        userName={me.name ?? ""}
        noticesUrl={noticesUrl()}
        copilotUrl={legacyCore() ? copilotUrl() : me.installed ? review : null}
        copilotApi={legacyCore() || (me.installed && copilotDock())}
        companion={legacyCore()}
        installed={me.installed}
      >
        {children}
      </Shell>
    </>
  );
}

export default async function AppLayout({
  children,
  params,
}: {
  children: ReactNode;
  params: Promise<{ locale: string }>;
}) {
  const { locale } = await params;
  setRequestLocale(locale);
  const t = await getTranslations("common");
  return (
    <Suspense
      fallback={
        <div data-slot="workspace-wait">
          {/* The private shell is streamed. Without scripting, its header never replaces this fallback. */}
          <noscript>
            <div className="mx-auto grid min-h-[60dvh] max-w-md content-center gap-3 px-5 py-8">
              <h1 className="text-xl font-bold">{locale === "fa" ? "فوری" : "Fori"}</h1>
              <p className="text-sm leading-7">{t("scriptHelp")}</p>
              <div className="flex flex-wrap gap-x-5 text-sm">
                {[locale, locale === "fa" ? "en" : "fa"].map((lang) => (
                  <a
                    key={lang}
                    href={lang === "fa" ? "/docs" : "/en/docs"}
                    hrefLang={lang}
                    lang={lang}
                    dir={lang === "fa" ? "rtl" : "ltr"}
                    className="inline-flex min-h-11 items-center underline"
                  >
                    {lang === "fa" ? "راهنمای فارسی فوری" : "Fori guide in English"}
                  </a>
                ))}
              </div>
            </div>
          </noscript>
          <LoadingScreen label={t("loading")} />
        </div>
      }
    >
      <SignedIn>{children}</SignedIn>
    </Suspense>
  );
}
