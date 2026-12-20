/** @jsxImportSource hono/jsx */
"use no memo";

import type { JSX } from "hono/jsx/jsx-runtime";
import { raw } from "hono/html";
import { getTranslations } from "next-intl/server";
import { themeScript } from "@resana/ui/theme-script";
import * as action from "@/app/[locale]/(public)/actions";
import { Destination, forDocument, parseForm, type Params, type Screen } from "./dispatch";
import { House, Languages, Monitor, Moon, RotateCcw, Sun } from "./icons";
import { PageTitle } from "./parts";

const headers = {
  "content-type": "text/html; charset=utf-8",
  "cache-control": "private, no-store",
};
const operations = {
  home: { sendCode: action.sendCode, verifyCode: action.verifyCode },
  ad: {},
  apply: { sendCode: action.sendCode, verifyCode: action.verifyCode, submitApplication: action.submitApplication },
  portal: {
    book: action.book,
    answerTransfer: action.answerTransfer,
    answerMove: action.answerMove,
    cancelBooking: action.cancelBooking,
    requestReview: action.requestReview,
    joinWaitlist: action.joinWaitlist,
    setPool: action.setPool,
    withdraw: action.withdraw,
  },
  fix: { fixAnswers: action.fixAnswers },
};

class Missing {}
export function missing(): never {
  throw new Missing();
}

function toRead(location: string) {
  return new Response(null, { status: 303, headers: { ...headers, location } });
}

export async function receive(request: Request, params: Params, area: Screen) {
  if (!isLocale(params.locale)) return new Response(null, { status: 404, headers });
  const parsed = await parseForm(request, area, params).catch(() => undefined);
  const actions: Record<string, (form: FormData) => Promise<void>> = operations[area];
  if (!parsed || !Object.hasOwn(actions, parsed.op)) return fallback(params, request, 400);
  try {
    await forDocument(() => actions[parsed.op]!(parsed.form));
  } catch (outcome) {
    if (outcome instanceof Destination) return toRead(outcome.path);
  }
  // An interrupted POST may already have taken effect. Never resubmit or
  // suggest that it was saved. Offer only a fresh read of its canonical path.
  return fallback(params, request, 503);
}

type Content = Awaited<JSX.Element>;
type Page<P> = (props: {
  params: Promise<P>;
  searchParams: Promise<Record<string, string>>;
}) => Promise<Content | { title: string; description: string; content: JSX.Element }>;
const isLocale = (locale: string) => locale === "fa" || locale === "en";

function currentPath(request: Request) {
  const url = new URL(request.url);
  const rest = url.pathname.replace(/^\/(en|fa)(?=\/|$)/, "").replace(/^\/+/, "");
  const query = new URLSearchParams();
  for (const field of ["t", "src", "session", "step", "notice", "error", "fresh", "mode"]) {
    const value = url.searchParams.get(field);
    if (value && value.length < 128 && !value.startsWith("otv_")) query.set(field, value);
  }
  return { rest: rest ? "/" + rest : "", query };
}
function locationFor(locale: string, request: Request) {
  const { rest, query } = currentPath(request);
  const base = (locale === "en" ? "/en" : "") + rest;
  return (base || "/") + (query.size ? "?" + query : "");
}

async function fallback(params: Params, request: Request, status: 400 | 404 | 503) {
  const t = await getTranslations("errors");
  const title = t(status === 404 ? "notFoundTitle" : "genericTitle");
  const body = (
    <section className="flex flex-col gap-4" role="alert">
      <PageTitle device="tools">{title}</PageTitle>
      <p>{t(status === 404 ? "notFoundBody" : "genericBody")}</p>
      {status !== 404 ? (
        <a className="btn" href={locationFor(params.locale, request)}>
          <RotateCcw />
          {t("retry")}
        </a>
      ) : null}
      <a className="btn outline" href={params.locale === "en" ? "/en" : "/"}>
        <House />
        {t("home")}
      </a>
    </section>
  );
  return documentResponse({ request, locale: params.locale, title, status, body });
}

export async function render<P extends Params>(request: Request, params: P, area: Screen, page: Page<P>) {
  if (!isLocale(params.locale)) return new Response(null, { status: 404, headers });
  const { query } = currentPath(request);
  try {
    const output = await forDocument(() =>
      page({ params: Promise.resolve(params), searchParams: Promise.resolve(Object.fromEntries(query)) }),
    );
    const t = await getTranslations();
    const ad = "content" in output ? output : undefined;
    const title =
      ad?.title ??
      t(
        area === "home"
          ? "meta.title"
          : area === "fix"
            ? "portal.fix.title"
            : area === "portal"
              ? "portal.title"
              : "apply.title",
      );
    return await documentResponse({
      request,
      locale: params.locale,
      title,
      description: ad?.description ?? t("meta.description"),
      publicPage: area === "ad" || area === "home",
      status: 200,
      body: "content" in output ? output.content : output,
    });
  } catch (error) {
    if (error instanceof Destination) return toRead(error.path);
    return fallback(params, request, error instanceof Missing ? 404 : 503);
  }
}

interface DocumentProps {
  request: Request;
  locale: string;
  title: string;
  description?: string;
  publicPage?: boolean;
  status: number;
  body: JSX.Element;
}

/** A single HTML document. All field values go through the escaping JSX
 * renderer. The inline script is the fixed shared theme bootstrap. */
async function documentResponse({ request, locale, title, description, publicPage, status, body }: DocumentProps) {
  const t = await getTranslations("public");
  const name = (await getTranslations("meta"))("name");
  const font = locale === "fa" ? "vazirmatn-arabic" : "sora-latin";
  const home = locale === "en" ? "/en" : "/";
  const page = (
    <html lang={locale} dir={locale === "fa" ? "rtl" : "ltr"} data-theme="dark" data-product="fori">
      <head>
        <meta charSet="utf-8" />
        <meta name="application-name" content={name} />
        <meta name="theme-color" content="#090909" />
        <meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover" />
        <title>{title === name ? name : title + " · " + name}</title>
        {description ? <meta name="description" content={description} /> : null}
        {!publicPage ? <meta name="robots" content="noindex, nofollow" /> : null}
        {[400, 700].map((weight) => (
          <link
            key={weight}
            rel="preload"
            as="font"
            type="font/woff2"
            crossOrigin="anonymous"
            href={"/mobile/" + font + "-" + weight + "-normal.woff2"}
          />
        ))}
        <link rel="stylesheet" href={"/mobile/entry-" + locale + ".css"} />
        <link rel="icon" href="/icon.svg" />
        <link rel="manifest" href="/manifest.webmanifest" />
        <link rel="apple-touch-icon" href="/apple-touch-icon.png" />
        <script>{raw(themeScript)}</script>
        <script defer type="module" src="/mobile/entry.js"></script>
      </head>
      <body>
        <a href="#main" className="skip">
          {t("skip")}
        </a>
        <header className="top">
          <a href={home}>
            <img width={36} height={36} src="/icon.svg" alt="" />
            <b>{name}</b>
          </a>
          <div className="applicant-controls">
            <button
              type="button"
              disabled
              id="theme"
              aria-haspopup="menu"
              aria-expanded="false"
              aria-controls="appearance"
              aria-label={t("theme")}
            >
              <Moon className="dark" />
              <Sun className="light" />
              <Monitor className="system" />
            </button>
            <div hidden role="menu" aria-label={t("theme")} id="appearance">
              <button type="button" role="menuitemradio" aria-checked="true" data-mode="dark">
                <Moon />
                {t("dark")}
              </button>
              <button type="button" role="menuitemradio" aria-checked="false" data-mode="light">
                <Sun />
                {t("light")}
              </button>
              <button type="button" role="menuitemradio" aria-checked="false" data-mode="system">
                <Monitor />
                {t("system")}
              </button>
            </div>
            <button
              type="button"
              disabled
              id="language"
              aria-haspopup="menu"
              aria-expanded="false"
              aria-controls="locales"
              aria-label={t("language")}
            >
              <Languages className="lucide-languages" />
            </button>
            <div hidden role="menu" aria-label={t("language")} id="locales">
              {["fa", "en"].map((lang) => (
                <a
                  key={lang}
                  role="menuitem"
                  hrefLang={lang}
                  lang={lang}
                  dir={lang === "fa" ? "rtl" : "ltr"}
                  href={locationFor(lang, request)}
                >
                  {lang === "fa" ? "فارسی" : "English"}
                </a>
              ))}
            </div>
          </div>
        </header>
        <main id="main">
          <div data-slot="applicant-fallback">
            <noscript>
              <p>{t("scriptHelp")}</p>
              <a lang="fa" hrefLang="fa" href="/">
                صفحهٔ اصلی فارسی
              </a>
              <a lang="en" hrefLang="en" href="/en">
                Home in English
              </a>
            </noscript>
          </div>
          {body}
        </main>
        <footer>{t("footer")}</footer>
      </body>
    </html>
  );
  return new Response("<!doctype html>" + (await page.toString()), { status, headers });
}
