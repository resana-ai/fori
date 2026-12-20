import { Alert } from "@resana/ui/alert";
import { ProductIcon } from "@resana/ui/product-icon";
import { ThemeToggle } from "@resana/ui/theme";
import { ArrowLeft, Languages } from "lucide-react";
import { getTranslations, setRequestLocale } from "next-intl/server";
import { Suspense } from "react";
import GuideArt from "@/components/guide-art";
import { HiringScene } from "@/components/hiring-scene";
import { BRAND_ID } from "@/lib/constants";

/** Why the last try did not get in, from the address (read at request time). */
async function SignInFailed({
  searchParams,
  text,
  fa,
}: {
  searchParams: Promise<{ auth?: string }>;
  text: string;
  fa: boolean;
}) {
  const { auth } = await searchParams;
  return auth === "failed" ? (
    <Alert tone="danger" title={text}>
      <a
        className="flex min-h-11 w-fit items-center font-semibold underline underline-offset-4"
        href={fa ? "/api/auth/login?retry=fa" : "/api/auth/login?retry=en"}
        referrerPolicy="no-referrer"
      >
        {fa ? "تلاش دوباره برای ورود" : "Retry sign-in"}
      </a>
    </Alert>
  ) : null;
}

export default async function Home({
  params,
  searchParams,
}: {
  params: Promise<{ locale: string }>;
  searchParams: Promise<{ auth?: string }>;
}) {
  const { locale } = await params;
  setRequestLocale(locale);
  const t = await getTranslations("home");
  const loginUrl = `/api/auth/login?returnTo=${locale === "en" ? "/en" : ""}/dashboard`;
  return (
    <main id="main">
      <Suspense>
        <SignInFailed searchParams={searchParams} text={t("signInFailed")} fa={locale === "fa"} />
      </Suspense>
      <HiringScene
        resources={<GuideArt locale={locale === "fa" ? "fa" : "en"} />}
        locale={locale}
        market={process.env.RESANA_DISCOVERY_URL}
        companionUrls={[process.env.KADR_WEB_URL, process.env.NIROO_PUBLIC_URL]}
        brand={
          <>
            <ProductIcon product={BRAND_ID} size={48} />
            {t("title")}
          </>
        }
        controls={
          <>
            <a
              href={locale === "fa" ? "/en" : "/"}
              className="inline-flex min-h-11 min-w-11 items-center justify-center gap-1.5"
              hrefLang={locale === "fa" ? "en" : "fa"}
              aria-label={locale === "fa" ? "English" : "فارسی"}
            >
              <Languages size={17} aria-hidden />
              <span dir="ltr">{locale === "fa" ? "EN" : "FA"}</span>
            </a>
            <ThemeToggle />
          </>
        }
        cta={
          <a href={loginUrl}>
            {t("start")}
            <ArrowLeft aria-hidden className="ltr:rotate-180" />
          </a>
        }
      />
    </main>
  );
}
