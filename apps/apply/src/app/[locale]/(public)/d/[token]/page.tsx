import { PageTitle } from "@resana/ui/page-art";
import { Badge } from "@resana/ui/badge";
import { Button } from "@resana/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@resana/ui/card";
import { Upload } from "lucide-react";
import { getLocale, getTranslations, setRequestLocale } from "next-intl/server";
import { DeviceCheck } from "@/components/device-check";
import { Expired, TokenFields } from "@/components/expired";
import { Notice, param } from "@/components/notice";
import { api, problemCode } from "@/lib/api/client";
import { formatter } from "@/lib/format";
import type { DocumentsView } from "@/lib/types";
import { uploadDocument } from "../../actions";

type Props = {
  params: Promise<{ locale: string; token: string }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
};

const OPEN = ["requested", "resend", "uploaded"];

export async function generateMetadata({ params }: Props) {
  const { locale } = await params;
  const t = await getTranslations({ locale, namespace: "documents" });
  return { title: t("title"), robots: { index: false } };
}

/** Documents the branch asked for: a photo or PDF each, scanned before anyone opens them. */
export default async function DocumentsPage({ params, searchParams }: Props) {
  const { locale, token } = await params;
  setRequestLocale(locale);
  const t = await getTranslations("documents");
  const f = formatter(await getLocale());
  const query = await searchParams;
  const { data, error } = await (
    await api()
  ).GET("/v1/public/document-requests/{token}", {
    params: { path: { token } },
  });
  if (!data) {
    if (problemCode(error) === "device_verification_required") {
      return (
        <>
          <Notice error={param(query, "error")} />
          <DeviceCheck error={error} token={token} back={`/d/${token}`} step={param(query, "step")} />
        </>
      );
    }
    return <Expired code={problemCode(error)} />;
  }
  const request = data as unknown as DocumentsView;
  return (
    <section className="flex flex-col gap-4">
      <header className="flex flex-col gap-1">
        <PageTitle className="text-xl font-bold" device="lock">
          {t("title")}
        </PageTitle>
        <p className="text-sm text-muted">
          {request.title} — {request.branch_name}
          {request.due_at ? ` — ${t("due", { when: f.date(request.due_at) })}` : ""}
        </p>
      </header>
      <Notice notice={param(query, "notice")} error={param(query, "error")} />
      {request.items.map((item) => (
        <Card key={item.item_id}>
          <CardHeader className="flex flex-row items-center justify-between gap-3">
            <CardTitle className="text-base">{item.label}</CardTitle>
            <Badge tone={item.status === "accepted" ? "product" : item.status === "resend" ? "warning" : "neutral"}>
              {t.has(`status.${item.status}`) ? t(`status.${item.status}`) : item.status}
            </Badge>
          </CardHeader>
          <CardContent className="flex flex-col gap-3 text-sm">
            {item.review_note ? <p className="text-warning-fg">{item.review_note}</p> : null}
            {item.files.length > 0 ? (
              <ul className="text-muted">
                {item.files.map((file, i) => (
                  <li key={`${file.name}-${i}`} dir="auto">
                    {file.name}
                  </li>
                ))}
              </ul>
            ) : null}
            {OPEN.includes(item.status) ? (
              <form action={uploadDocument} className="flex flex-col gap-2">
                <TokenFields token={token} />
                <input type="hidden" name="item_id" value={item.item_id} />
                <label className="flex flex-col gap-1">
                  <span className="font-medium">{t("file")}</span>
                  <input
                    type="file"
                    name="file"
                    required
                    accept="image/jpeg,image/png,image/heic,application/pdf"
                    className="text-sm file:me-3 file:rounded-control file:border-0 file:bg-surface-2 file:px-3 file:py-2"
                  />
                </label>
                <Button type="submit" variant="product">
                  <Upload aria-hidden />
                  {t("upload")}
                </Button>
              </form>
            ) : null}
          </CardContent>
        </Card>
      ))}
      <p className="text-xs text-muted">{t("privacy")}</p>
    </section>
  );
}
