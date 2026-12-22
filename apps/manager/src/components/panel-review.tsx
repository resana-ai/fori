"use client";

import { ArrowUpRight, Sparkles } from "lucide-react";
import { useLocale } from "next-intl";
import { createContext, useContext, type ReactNode } from "react";
import { launchUrl, menuLinks } from "@/lib/copilot-launcher";
import styles from "./hiring-scene.module.css";

const labels = {
  fori_branch: ["Review this branch’s hiring funnel", "بررسی مراحل جذب این شعبه"],
  fori_branches: ["Review branch coverage", "کدام شعبه‌ها نیرو کم دارند؟"],
  offer_checks: ["Check salary and verification options", "بررسی حقوق و گزینه‌های استعلام"],
  staffing: ["Compare branches and hiring projects", "مقایسه‌ی شعبه‌ها و پروژه‌های استخدام"],
  pipeline_insights: ["Review organization activity · 30 days", "بررسی فعالیت ۳۰ روز اخیر سازمان"],
} as const;

export type ReviewKey = keyof typeof labels;
const Workspace = createContext<string | null>(null);

/** Only the authenticated shell provides this link, never the current URL or search text. */
export function ReviewScope({ href, children }: { href: string | null; children: ReactNode }) {
  return <Workspace.Provider value={href}>{children}</Workspace.Provider>;
}

export function PanelReview({ review, subject }: { review: ReviewKey; subject?: string | undefined }) {
  const fa = useLocale() === "fa";
  const lang = fa ? "fa" : "en";
  const link = menuLinks(useContext(Workspace), lang)[0];
  if (!link) return null;
  const url = new URL(link.href);
  const org = url.searchParams.get("org");
  if (!org) return null;
  url.search = "";
  let href: string | null;
  if (review === "fori_branch") {
    href = launchUrl(url.href, org, subject ?? "", lang);
  } else if (review === "pipeline_insights") {
    href = link.href;
  } else {
    url.search = new URLSearchParams({ org, lang, playbook: review }).toString();
    href = url.href;
  }
  if (!href) return null;
  if (review !== "pipeline_insights") {
    const destination = new URL(href);
    destination.searchParams.set(
      "guidance",
      review === "fori_branch" ? "handover" : review === "offer_checks" ? "risks" : "actions",
    );
    href = destination.href;
  }
  return (
    <a className={styles.review} href={href} target="_blank" rel="noopener noreferrer" referrerPolicy="no-referrer">
      <Sparkles size={16} strokeWidth={1.6} aria-hidden />
      <span>{fa ? "دیدن در دستیار هوشمند" : "AI preview in Copilot"}</span>
      <span>{labels[review][fa ? 1 : 0]}</span>
      <ArrowUpRight size={15} strokeWidth={1.6} aria-hidden />
    </a>
  );
}
