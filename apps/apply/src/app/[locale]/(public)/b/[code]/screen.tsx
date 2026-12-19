/** @jsxImportSource hono/jsx */
"use no memo";
import { PageTitle, Card, CardContent, AppLink } from "@/mobile/parts";
import { MapPin } from "@/mobile/icons";
import { missing as notFound } from "@/mobile/render";
import { getTranslations, setRequestLocale } from "next-intl/server";
import { api } from "@/lib/api/client";

type Props = { params: Promise<{ locale: string; code: string }> };

interface Landing {
  branch: { name: string; city: string | null; district: string | null; address_text: string; status: string };
  openings: Listing[];
  nearby: Listing[];
}
interface Listing {
  slug: string;
  title: string;
  branch_name: string;
  district: string | null;
  pay: string;
}

async function load(code: string): Promise<Landing> {
  const { data } = await (
    await api()
  ).GET("/v1/public/branches/{public_code}/openings", {
    params: { path: { public_code: code } },
  });
  if (!data) notFound();
  return data as unknown as Landing;
}

function List({ items }: { items: Listing[] }) {
  return (
    <ul className="flex flex-col gap-3">
      {items.map((o) => (
        <li key={o.slug}>
          <Card className="listing">
            <AppLink href={`/j/${o.slug}`} className="flex flex-col gap-1 p-4">
              <span className="font-bold">{o.title}</span>
              <span className="text-sm text-muted">
                {o.branch_name}
                {o.district ? ` — ${o.district}` : ""}
              </span>
              <span className="text-sm">{o.pay}</span>
            </AppLink>
          </Card>
        </li>
      ))}
    </ul>
  );
}

/** The branch poster's QR: this branch's open ads, else open ads nearby. */
export default async function BranchPage({ params }: Props) {
  const { locale, code } = await params;
  setRequestLocale(locale);
  const t = await getTranslations("branch");
  const { branch, openings, nearby } = await load(code);
  return {
    title: t("title", { name: branch.name }),
    description: branch.address_text,
    content: (
      <section className="flex flex-col gap-4">
        <header className="flex flex-col gap-1">
          <PageTitle className="text-2xl font-bold" device="people">
            {t("title", { name: branch.name })}
          </PageTitle>
          <p className="text-sm text-muted">{branch.address_text}</p>
        </header>
        {openings.length > 0 ? (
          <List items={openings} />
        ) : (
          <Card tone="sunken">
            <CardContent className="pt-6 text-sm">{t("none")}</CardContent>
          </Card>
        )}
        {nearby.length > 0 ? (
          <>
            <h2 className="font-bold">
              <MapPin aria-hidden className="me-2 inline-block size-4 shrink-0 align-[-0.15em] text-muted" />
              {t("nearby")}
            </h2>
            <List items={nearby} />
          </>
        ) : null}
      </section>
    ),
  };
}
