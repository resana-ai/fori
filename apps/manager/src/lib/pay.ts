import type { Formatter } from "./format";

/** Pay as the API holds it: whole Rials, a period and whether insurance is included. */
export interface PayView {
  min: { amount: number };
  max?: { amount: number } | null;
  period: "hourly" | "daily" | "monthly";
  insurance: boolean;
}

/** The words a pay line needs: `pay.range`, `pay.period.*`, `pay.insured`, `pay.uninsured`, `pay.line`. */
export type PayWords = (key: string, values?: Record<string, string>) => string;

/**
 * One line of pay in the reader's language: "15,000,000 to 19,000,000 Toman per month, with
 * insurance". The API's own `display` is Persian text for the candidate and is not used here.
 */
export function payLine(pay: PayView, f: Formatter, words: PayWords): string {
  const single = !pay.max || pay.max.amount === pay.min.amount;
  const amount = single
    ? f.money(pay.min)
    : words("range", { min: f.number(Math.trunc(pay.min.amount / 10)), max: f.money(pay.max) });
  return words("line", {
    amount,
    period: words(`period.${pay.period}`),
    insurance: words(pay.insurance ? "insured" : "uninsured"),
  });
}
