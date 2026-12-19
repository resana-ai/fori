import "@resana/ui/fonts.css";
import "@/styles/globals.css";
import { UIProvider } from "@resana/ui/provider";
import { themeScript } from "@resana/ui/theme-script";
import type { Metadata, Viewport } from "next";
import { notFound } from "next/navigation";
import { hasLocale, NextIntlClientProvider } from "next-intl";
import { getMessages, getTranslations, setRequestLocale } from "next-intl/server";
import type { ReactNode } from "react";
import { routing } from "@/i18n/routing";
import { PRODUCT } from "@/lib/constants";

export function generateStaticParams() {
  return routing.locales.map((locale) => ({ locale }));
}

export async function generateMetadata({ params }: { params: Promise<{ locale: string }> }): Promise<Metadata> {
  const { locale } = await params;
  const t = await getTranslations({ locale, namespace: "meta" });
  return {
    title: { default: t("title"), template: `%s · ${t("name")}` },
    description: t("description"),
    applicationName: t("name"),
    icons: { icon: "/icon.svg", apple: "/apple-touch-icon.png" }, // from @resana/ui brand art
    manifest: "/manifest.webmanifest",
  };
}

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
  themeColor: "#090909",
};

export default async function LocaleLayout({
  children,
  params,
}: {
  children: ReactNode;
  params: Promise<{ locale: string }>;
}) {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) notFound();
  setRequestLocale(locale);
  // Only the client error boundary needs translated messages. The public
  // server components render the other namespaces directly in the HTML.
  const { errors } = await getMessages({ locale });
  return (
    <html
      data-theme="dark"
      lang={locale}
      dir={locale === "fa" ? "rtl" : "ltr"}
      data-product={PRODUCT}
      suppressHydrationWarning
    >
      <head>
        {/* applies the saved light/dark choice before first paint */}
        <script dangerouslySetInnerHTML={{ __html: themeScript }} />
      </head>
      <body className="min-h-dvh bg-bg font-sans text-fg antialiased">
        <NextIntlClientProvider messages={{ errors }}>
          <UIProvider locale={locale}>{children}</UIProvider>
        </NextIntlClientProvider>
      </body>
    </html>
  );
}
