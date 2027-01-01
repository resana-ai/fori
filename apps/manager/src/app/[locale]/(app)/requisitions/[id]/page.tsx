import { Alert } from "@resana/ui/alert";
import { Badge } from "@resana/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@resana/ui/card";
import { crumbLink } from "@/components/app-link";
import { PageHeader } from "@resana/ui/page-header";
import { SkeletonCards } from "@resana/ui/skeleton";
import { Table, TBody, TD, TH, THead, TR } from "@resana/ui/table";
import { Briefcase, Megaphone } from "lucide-react";
import { getLocale, getTranslations, setRequestLocale } from "next-intl/server";
import { Suspense } from "react";
import { ActionButton } from "@/components/action-form";
import { Status } from "@/components/status";
import { api } from "@/lib/api/client";
import { unwrap } from "@/lib/api/server";
import { formatter } from "@/lib/format";
import { payLine } from "@/lib/pay";
import { payWords } from "@/lib/pay-words";
import { changeState } from "../actions";
import { AdPreview } from "./ad-preview";
import { BoardAds } from "./board-ads";

type Props = { params: Promise<{ locale: string; id: string }> };

export async function generateMetadata({ params }: Props) {
  const { locale } = await params;
  const t = await getTranslations({ locale, namespace: "requisitions" });
  return { title: t("detail") };
}

async function Requisition({ id }: { id: string }) {
  const t = await getTranslations("requisitions");
  const f = formatter(await getLocale());
  const words = await payWords();
  const r = unwrap(
    await (await api()).GET("/v1/requisitions/{requisition_id}", { params: { path: { requisition_id: id } } }),
  );
  const client = await api();
  const [channels, posted] = await Promise.all([
    client.GET("/v1/channels").then((result) => result.data ?? []),
    Promise.all(
      r.openings.map(async (o) => {
        const path = { params: { path: { opening_id: o.id } } };
        const [publications, companion] = await Promise.all([
          client.GET("/v1/openings/{opening_id}/publications", path).then((result) => result.data ?? []),
          client.GET("/v1/openings/{opening_id}/companion", path).then((result) => result.data?.tasks ?? []),
        ]);
        return { opening: o, publications: Array.isArray(publications) ? publications : [], tasks: companion };
      }),
    ),
  ]);
  const names = Object.fromEntries(
    channels.map((c) => [
      c.channel,
      t.has(`form.channelNames.${c.channel}`) ? t(`form.channelNames.${c.channel}`) : c.name,
    ]),
  );
  const blocking = r.lint_findings.filter((x) => x.severity === "block");
  const step = (
    name: "open" | "pause" | "resume" | "close" | "duplicate",
    variant: "primary" | "outline" | "danger-ghost" = "outline",
  ) => (
    <ActionButton
      key={name}
      variant={variant}
      action={changeState}
      fields={{ requisition_id: id, step: name }}
      confirm={
        name === "close"
          ? { title: t("confirmClose"), description: t("confirmCloseBody"), label: t("steps.close"), tone: "danger" }
          : undefined
      }
    >
      {t(`steps.${name}`)}
    </ActionButton>
  );
  return (
    <div className="flex flex-col gap-6">
      <Card>
        <CardHeader>
          <CardTitle className="flex flex-wrap items-center gap-2">
            {r.title} <Status value={r.status} />
          </CardTitle>
        </CardHeader>
        <CardContent className="flex flex-col gap-3 text-sm">
          <p>
            {t("pay")}: {payLine(r.pay, f, words)}
          </p>
          {r.shifts.length > 0 ? (
            <p>
              {t("shifts")}:{" "}
              {r.shifts
                .map((s) => `${String(s.name)} ${f.digits(String(s.start))}–${f.digits(String(s.end))}`)
                .join(f.locale === "fa" ? "، " : ", ")}
            </p>
          ) : null}
          {r.pay_issues.includes("below_minimum") ? <Alert tone="warning">{t("belowMinimum")}</Alert> : null}
          {blocking.length > 0 ? (
            <Alert tone="danger" title={t("lintTitle")}>
              {blocking.map((x) => `«${x.term}» — ${x.suggestion}`).join(" · ")}
            </Alert>
          ) : null}
          <div className="flex flex-wrap gap-2">
            {r.status === "draft" ? step("open", "primary") : null}
            {r.status === "open" ? step("pause") : null}
            {r.status === "paused" ? step("resume", "primary") : null}
            {["draft", "open", "paused"].includes(r.status) ? step("close", "danger-ghost") : null}
            {step("duplicate")}
          </div>
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle icon={<Briefcase aria-hidden />}>{t("openings")}</CardTitle>
        </CardHeader>
        <CardContent>
          <Table aria-label={t("openings")}>
            <THead>
              <TR>
                <TH>{t("branch")}</TH>
                <TH>{t("filled")}</TH>
                <TH>{t("status")}</TH>
                <TH>{t("adPage")}</TH>
              </TR>
            </THead>
            <TBody>
              {r.openings.map((o) => (
                <TR key={o.id}>
                  <TD mobileLabel={t("branch")} className="font-medium">
                    {o.branch_name} {o.suspended ? <Badge tone="danger">{t("suspended")}</Badge> : null}
                  </TD>
                  <TD mobileLabel={t("filled")}>
                    {f.number(o.filled_count)} / {f.number(o.headcount)}
                  </TD>
                  <TD mobileLabel={t("status")}>
                    <Status value={o.status} />
                  </TD>
                  <TD mobileLabel={t("adPage")}>
                    <bdi className="num-latin" dir="ltr">
                      /j/{o.slug}
                    </bdi>
                  </TD>
                </TR>
              ))}
            </TBody>
          </Table>
        </CardContent>
      </Card>
      {r.openings.length > 0 && (
        <AdPreview
          key={id}
          requisition={id}
          branches={r.openings.map(({ branch_id, branch_name }) => ({ id: branch_id, name: branch_name }))}
        />
      )}
      {posted.some((row) => row.publications.length > 0) ? (
        <Card>
          <CardHeader>
            <CardTitle icon={<Megaphone aria-hidden />}>{t("boards.title")}</CardTitle>
          </CardHeader>
          <CardContent className="flex flex-col gap-5">
            {posted.map((row) => (
              <section key={row.opening.id} aria-label={row.opening.branch_name} className="flex flex-col gap-1">
                <h3 className="text-sm font-semibold">{row.opening.branch_name}</h3>
                <BoardAds publications={row.publications} tasks={row.tasks} names={names} />
              </section>
            ))}
          </CardContent>
        </Card>
      ) : null}
    </div>
  );
}

async function RequisitionView({ params }: Props) {
  const { locale, id } = await params;
  setRequestLocale(locale);
  const t = await getTranslations("requisitions");
  return (
    <>
      <PageHeader
        title={t("detail")}
        renderLink={crumbLink}
        breadcrumbs={[{ label: t("title"), href: "/requisitions" }]}
      />
      <Suspense fallback={<SkeletonCards count={2} label={t("loading")} />}>
        <Requisition id={id} />
      </Suspense>
    </>
  );
}

export default function RequisitionPage(props: Props) {
  return (
    <Suspense fallback={<SkeletonCards count={2} />}>
      <RequisitionView {...props} />
    </Suspense>
  );
}
