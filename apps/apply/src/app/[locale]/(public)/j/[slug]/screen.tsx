/** @jsxImportSource hono/jsx */
"use no memo";
import { mapLink } from "@/mobile/parts";
import { PageTitle, Badge, Button, Card, CardContent, CardHeader, CardTitle, AppLink } from "@/mobile/parts";
import { raw } from "hono/html";
import { FileText, SquareArrowOutUpRight } from "@/mobile/icons";
import { missing as notFound } from "@/mobile/render";
import { getTranslations, setRequestLocale } from "next-intl/server";
import { Notice, param } from "@/mobile/notice";
import { api } from "@/lib/api/client";
import { applicationPath } from "@/lib/apply-session";
import type { Opening } from "@/lib/types";

type Props = {
  params: Promise<{ locale: string; slug: string }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
};

async function load(slug: string): Promise<Opening> {
  const { data, response } = await (await api()).GET("/v1/public/openings/{slug}", { params: { path: { slug } } });
  if (response.status === 404 || !data) notFound();
  return data as unknown as Opening;
}

export default async function OpeningPage({ params, searchParams }: Props) {
  const { locale, slug } = await params;
  setRequestLocale(locale);
  const t = await getTranslations("ad");
  const opening = await load(slug);
  const map = mapLink(opening.branch.map_url);
  const query = await searchParams;
  const tracking = param(query, "t");
  const applyHref = applicationPath(slug, tracking, param(query, "src"));
  return {
    title: opening.title + " — " + opening.branch.name,
    description: opening.company.name + " — " + opening.pay.display,
    content: (
      <article className="flex flex-col gap-4">
        <script type="application/ld+json">{raw(JSON.stringify(opening.job_posting).replace(/</g, "\\u003c"))}</script>
        <Notice notice={param(query, "notice")} />
        <header className="flex flex-col gap-1">
          <p className="text-sm text-muted">
            {opening.company.name} {opening.company.verified ? <Badge tone="product">{t("verified")}</Badge> : null}
          </p>
          <PageTitle className="text-2xl font-bold" device="board">
            {opening.title}
          </PageTitle>
          <p className="text-muted">
            {t("branch", { name: opening.branch.name })} — {opening.branch.district ?? opening.branch.city}
          </p>
        </header>
        {opening.status !== "open" ? (
          <Card tone="sunken">
            <CardContent className="flex flex-col gap-3 pt-6">
              <p className="font-medium">{opening.status === "paused" ? t("paused") : t("closed")}</p>
              {opening.other_openings.length > 0 ? (
                <ul className="flex flex-col gap-2">
                  {opening.other_openings.map((o) => (
                    <li key={o.slug}>
                      <AppLink href={`/j/${o.slug}`} className="underline">
                        {o.title} — {o.branch_name}
                      </AppLink>
                      <span className="text-sm text-muted"> — {o.pay}</span>
                    </li>
                  ))}
                </ul>
              ) : null}
            </CardContent>
          </Card>
        ) : null}
        <Card>
          <CardHeader>
            <CardTitle className="text-lg">{opening.pay.display}</CardTitle>
          </CardHeader>
          <CardContent className="flex flex-col gap-3 text-sm">
            <p>
              {t("employment")}: {opening.employment_label}
            </p>
            <p>
              {t("shifts")}: {opening.shifts.map((s) => s.label).join("، ")}
            </p>
            {opening.description ? <p className="whitespace-pre-line">{opening.description}</p> : null}
            <p>
              {t("address")}: {opening.branch.address_text}
              {map ? (
                <>
                  {" "}
                  <a href={map} target="_blank" rel="noopener noreferrer" className="underline">
                    {t("map")}
                  </a>
                </>
              ) : null}
            </p>
            {opening.required_documents.length > 0 ? (
              <p>
                {t("documents")}: {opening.required_documents.map((d) => d.label).join("، ")}
              </p>
            ) : null}
            {opening.deadline_display ? (
              <p>
                {t("deadline")}: {opening.deadline_display}
              </p>
            ) : null}
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle className="text-base">
              <FileText aria-hidden className="me-2 inline-block size-4 shrink-0 align-[-0.15em] text-muted" />
              {t("rules")}
            </CardTitle>
          </CardHeader>
          <CardContent className="flex flex-col gap-2 text-sm">
            <ul className="list-disc ps-5">
              {opening.rules.map((r) => (
                <li key={r.type}>{r.candidate_text}</li>
              ))}
            </ul>
            <p className="text-muted">{opening.ordering_text}</p>
          </CardContent>
        </Card>
        {opening.status === "open" ? (
          <Button asChild size="lg" className="sticky bottom-4">
            <AppLink href={applyHref}>
              <SquareArrowOutUpRight aria-hidden />
              {t("apply")}
            </AppLink>
          </Button>
        ) : null}
        <p className="text-center text-xs text-muted">
          {t("noMoney")}{" "}
          <AppLink href={`/j/${slug}/report`} className="underline">
            {t("report")}
          </AppLink>
        </p>
      </article>
    ),
  };
}
