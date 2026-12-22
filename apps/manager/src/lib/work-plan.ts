import type { components } from "@/lib/api/schema";

export type Label = readonly [string, string];

export interface WorkItem {
  id: string;
  title: string;
  detail: Label;
  action: Label;
  href: string;
  urgent: boolean;
  sort: number;
}

/** The handover contains only fixed workflow actions and counts, never record fields. */
export function summary(items: WorkItem[], fa: boolean): string {
  const counts = new Map<string, number>();
  for (const item of items) {
    const action = item.action[fa ? 1 : 0];
    counts.set(action, (counts.get(action) ?? 0) + 1);
  }
  return Array.from(counts, ([label, count]) => label + " · " + count.toLocaleString(fa ? "fa" : "en")).join("\n");
}

export function prioritize(items: WorkItem[]) {
  return [...items].sort((a, b) => Number(b.urgent) - Number(a.urgent) || a.sort - b.sort);
}

type Applicant = Pick<
  components["schemas"]["ApplicationItem"],
  "id" | "first_name" | "phone_masked" | "branch_prefs" | "title" | "status" | "booking" | "applied_at"
>;

const next: Record<string, Label> = {
  submitted: ["Review application", "بررسی درخواست"],
  eligible: ["Arrange interview", "هماهنگی مصاحبه"],
  needs_review: ["Resolve questions", "روشن کردن سؤال‌ها"],
  waitlisted: ["Check capacity", "بررسی ظرفیت"],
  booked: ["Prepare interview", "آماده شدن برای مصاحبه"],
  interviewed: ["Record decision", "ثبت تصمیم"],
  trial: ["Check trial shift", "پیگیری شیفت آزمایشی"],
  on_hold: ["Revisit hold", "پیگیری افراد در انتظار"],
  offered: ["Follow up on offer", "پیگیری پیشنهاد"],
};

export function shiftPlan(cards: Applicant[], now: number): WorkItem[] {
  return cards.flatMap((card): WorkItem[] => {
    const action = Object.hasOwn(next, card.status) ? next[card.status] : undefined;
    if (!action) return [];
    const branch = card.branch_prefs
      .map((b) => b.name)
      .filter(Boolean)
      .join("، ");
    const role = [card.title, branch].filter(Boolean).join(" · ");
    const suffix = card.phone_masked.slice(-4);
    const applied = Date.parse(card.applied_at);
    const day = 86_400_000;
    const days = Number.isFinite(applied) ? Math.max(0, Math.floor((now - applied) / day)) : 0;
    const date = card.booking?.starts_at;
    const start = typeof date === "string" ? Date.parse(date) : NaN;
    const booked = card.status === "booked" && Number.isFinite(start);
    const passed = booked && start <= now;
    const urgent = booked
      ? start <= now + day
      : ["needs_review", "interviewed", "trial"].includes(card.status) || days >= 3;
    const time = (lang: string) =>
      new Intl.DateTimeFormat(lang, {
        dateStyle: "medium",
        timeStyle: "short",
        timeZone: "Asia/Tehran",
      }).format(start);
    return [
      {
        id: card.id,
        title: [card.first_name || card.title, suffix && "••" + suffix].filter(Boolean).join(" · "),
        href: "/applications/" + encodeURIComponent(card.id),
        urgent,
        sort: booked ? start : applied || now,
        detail: [
          role +
            " · " +
            (booked
              ? time("en-GB")
              : days === 0
                ? "Applied within 24h"
                : days + (days === 1 ? " day since applying" : " days since applying")),
          role +
            " · " +
            (booked
              ? time("fa-IR")
              : days === 0
                ? "درخواست در ۲۴ ساعت اخیر"
                : days.toLocaleString("fa") + " روز از درخواست گذشته"),
        ],
        action: passed ? ["Check attendance", "بررسی حضور"] : action,
      },
    ];
  });
}
