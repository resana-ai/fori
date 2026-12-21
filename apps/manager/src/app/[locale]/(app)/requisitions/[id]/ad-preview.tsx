"use client";

import { Copy, FileText } from "lucide-react";
import { useLocale } from "next-intl";
import { useState } from "react";
import { ActionForm, SubmitButton } from "@/components/action-form";
import type { components } from "@/lib/api/schema";
import { previewAd } from "../actions";

type Preview = components["schemas"]["AdPreviewItem"];

export function AdPreview({
  requisition,
  branches,
}: {
  requisition: string;
  branches: { id: string; name: string }[];
}) {
  const fa = useLocale() === "fa";
  const [branch, setBranch] = useState(branches[0]?.id ?? "");
  const [polish, setPolish] = useState(false);
  const [result, setResult] = useState<Preview | null>();
  const [copied, setCopied] = useState("");
  const preview = result?.branch_id === branch ? result : null;
  const revisions = preview?.match_ok && preview.polished ? preview.polished : null;

  function version(text: string, label: string) {
    return (
      <div>
        <div className="flex items-center justify-between gap-2 border-b border-line py-2">
          <strong>{label}</strong>
          <button
            type="button"
            className="inline-flex items-center gap-2 rounded-lg px-3 py-2 hover:bg-surface"
            onClick={async () => {
              try {
                await navigator.clipboard.writeText(text);
                setCopied(label);
              } catch {
                setCopied("manual");
              }
            }}
          >
            <Copy className="size-4" aria-hidden />
            {copied === label ? (fa ? "کپی شد" : "Copied") : fa ? "کپی" : "Copy"}
          </button>
        </div>
        <p dir="auto" className="mt-3 select-text whitespace-pre-wrap break-words leading-8">
          {text}
        </p>
      </div>
    );
  }

  return (
    <section className="border-y border-line py-5 text-sm" data-ad-preview="">
      <h2 className="flex items-center gap-2 text-lg font-semibold">
        <FileText className="size-5" aria-hidden />
        {fa ? "پیش‌نمایش آگهی شعبه" : "Branch ad preview"}
      </h2>
      <p className="mt-2 text-muted">
        {fa
          ? "حقوق، شیفت و لینک درخواست را قبل از انتشار بررسی کنید. اینجا چیزی منتشر نمی‌شود."
          : "Check pay, shifts and the application link before publishing. Previewing never publishes an ad."}
      </p>
      <ActionForm
        action={previewAd}
        className="my-4 flex flex-wrap items-center gap-4"
        onSuccess={(response) => {
          setCopied("");
          setResult(response.data?.items[0] ?? null);
        }}
      >
        <input type="hidden" name="requisition_id" value={requisition} />
        <select
          className="max-w-full rounded-lg border border-line bg-surface px-3 py-2"
          name="branch_id"
          aria-label={fa ? "شعبه" : "Branch"}
          value={branch}
          onChange={(e) => {
            setResult(undefined);
            setBranch(e.target.value);
          }}
        >
          {branches.map((b) => (
            <option key={b.id} value={b.id}>
              {b.name}
            </option>
          ))}
        </select>
        <label className="flex items-center gap-2">
          <input
            name="polish"
            type="checkbox"
            checked={polish}
            onChange={(e) => {
              setResult(undefined);
              setPolish(e.target.checked);
            }}
          />
          {fa ? "متن آگهی برای پیشنهاد ویرایش به هوش مصنوعی فرستاده شود" : "Send this ad to AI for an optional edit"}
        </label>
        <SubmitButton>{fa ? "ساخت پیش‌نمایش" : "Generate preview"}</SubmitButton>
      </ActionForm>
      <div aria-live="polite">
        {result === null && (fa ? "این شعبه آگهی فعالی ندارد." : "There is no ad for this branch.")}
        {preview && (
          <>
            {polish && !revisions && (
              <p className="py-2 text-muted">
                {fa
                  ? "هوش مصنوعی پیشنهاد قابل استفاده‌ای نداد. متن خودتان همان است که بود."
                  : "No verified edit was available. The original is unchanged."}
              </p>
            )}
            <div className={revisions ? "grid gap-6 lg:grid-cols-2" : "max-w-3xl"}>
              {version(preview.text, fa ? "متن اصلی" : "Original")}
              {revisions && version(revisions, fa ? "پیشنهاد برای بررسی" : "Suggested edit for review")}
            </div>
            {copied === "manual" && (fa ? "متن را انتخاب و کپی کنید." : "Select and copy the text manually.")}
          </>
        )}
      </div>
    </section>
  );
}
