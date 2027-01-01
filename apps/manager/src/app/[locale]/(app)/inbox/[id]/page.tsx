import { Card, CardContent, CardHeader, CardTitle } from "@resana/ui/card";
import { Field } from "@resana/ui/field";
import { Textarea } from "@resana/ui/input";
import { PageHeader } from "@resana/ui/page-header";
import { NativeSelect } from "@resana/ui/select";
import { SkeletonCards } from "@resana/ui/skeleton";
import { getLocale, getTranslations, setRequestLocale } from "next-intl/server";
import { Suspense } from "react";
import { Refine } from "@/components/refine";
import { ActionButton, ActionForm, SubmitButton } from "@/components/action-form";
import { AppLink, crumbLink } from "@/components/app-link";
import { PageDraft } from "@/components/page-ai";
import { Status } from "@/components/status";
import { cn } from "@resana/ui/cn";
import { api } from "@/lib/api/client";
import { unwrap } from "@/lib/api/server";
import { formatter } from "@/lib/format";
import { inboxQuery, type InboxParams } from "@/lib/inbox-query";
import { closeThread, reply } from "../actions";

type Props = { params: Promise<{ locale: string; id: string }>; searchParams: Promise<InboxParams> };

interface ThreadView {
  id: string;
  first_name: string;
  application_id: string;
  status: string;
  messages: { id: string; direction: "in" | "out"; body: string; from_voice: boolean; at: string }[];
}

export async function generateMetadata({ params }: Props) {
  const { locale } = await params;
  const t = await getTranslations({ locale, namespace: "inbox" });
  return { title: t("thread") };
}

async function Thread({ id }: { id: string }) {
  const t = await getTranslations("inbox");
  const f = formatter(await getLocale());
  const thread = unwrap(
    await (await api()).GET("/v1/inbox/{thread_id}", { params: { path: { thread_id: id } } }),
  ) as unknown as ThreadView;
  return (
    <div className="flex flex-col gap-6">
      <Card>
        <CardHeader>
          <CardTitle className="flex flex-wrap items-center gap-2">
            <AppLink href={`/applications/${thread.application_id}`} className="hover:underline">
              {thread.first_name}
            </AppLink>
            <Status value={thread.status} />
          </CardTitle>
        </CardHeader>
        <CardContent>
          <ol className="flex flex-col gap-3">
            {thread.messages.map((m) => (
              <li
                key={m.id}
                className={cn(
                  "max-w-[80%] rounded-xl px-4 py-2 text-sm",
                  m.direction === "in" ? "self-start bg-surface-2" : "self-end bg-product-soft",
                )}
              >
                <p className="whitespace-pre-line">{m.body}</p>
                <p className="mt-1 text-xs text-muted">
                  {m.from_voice ? `${t("voice")} · ` : ""}
                  {f.dateTime(m.at)}
                </p>
              </li>
            ))}
          </ol>
        </CardContent>
      </Card>
      {thread.status !== "closed" ? (
        <Card>
          <CardContent className="pt-6">
            <ActionForm action={reply} reset className="flex flex-col gap-3" aria-label={t("reply")}>
              <input type="hidden" name="thread_id" value={id} />
              <Field label={t("template")} optional>
                <NativeSelect name="template" defaultValue="">
                  <option value="">{t("noTemplate")}</option>
                  {["address", "documents", "time", "thanks"].map((key) => (
                    <option key={key} value={key}>
                      {t(`templates.${key}`)}
                    </option>
                  ))}
                </NativeSelect>
              </Field>
              <Field label={t("text")} optional>
                <Textarea name="text" rows={3} maxLength={1000} />
              </Field>
              <Refine
                surface="inbox_reply"
                field="Reply from a branch to an applicant"
                actions={["clearer", "shorten", "friendly", "fix"]}
                target="text"
              />
              <PageDraft
                locale={f.locale}
                target="text"
                surface="inbox_reply"
                label={f.locale === "fa" ? "پیش‌نویس پاسخ با هوش مصنوعی" : "Draft a reply with AI"}
                instruction="Write a short, kind reply from the branch to the applicant's latest message, in the language the applicant wrote in. Answer only what the thread and the chosen template allow; promise nothing else. No greeting line with a name unless the thread shows one."
                context={{
                  thread: thread.messages.slice(-6).map((m) => ({
                    from: m.direction === "in" ? "applicant" : "branch",
                    text: m.body.slice(0, 600),
                  })),
                }}
              />
              <div className="flex flex-wrap gap-2">
                <SubmitButton>{t("reply")}</SubmitButton>
                <ActionButton variant="ghost" action={closeThread} fields={{ thread_id: id }}>
                  {t("close")}
                </ActionButton>
              </div>
            </ActionForm>
          </CardContent>
        </Card>
      ) : null}
    </div>
  );
}

export default async function ThreadPage({ params, searchParams }: Props) {
  const { locale, id } = await params;
  const back = inboxQuery(await searchParams).href();
  setRequestLocale(locale);
  const t = await getTranslations("inbox");
  return (
    <>
      <PageHeader title={t("thread")} renderLink={crumbLink} breadcrumbs={[{ label: t("title"), href: back }]} />
      <Suspense fallback={<SkeletonCards count={1} label={t("loading")} />}>
        <Thread id={id} />
      </Suspense>
    </>
  );
}
