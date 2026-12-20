import {
  formatDate,
  formatDateTime,
  formatNumber,
  formatPercent,
  formatTime,
  formatToman,
  type Locale,
  localizeDigits,
} from "@resana/ui/format";

/** One object with every display formatter for a locale (Persian digits, Jalali dates, Toman). */
export function formatter(locale: string) {
  const l: Locale = locale === "en" ? "en" : "fa";
  return {
    locale: l,
    number: (value: number) => formatNumber(value, l),
    percent: (ratio: number | null | undefined, digits = 0) => (ratio == null ? "—" : formatPercent(ratio, l, digits)),
    /** Rials (the API's integer money) → "۱۵٬۰۰۰٬۰۰۰ تومان". */
    money: (money: { amount: number } | number | null | undefined) =>
      money == null ? "—" : formatToman(typeof money === "number" ? money : money.amount, l),
    date: (iso: string | null | undefined) => (iso ? formatDate(iso, l) : "—"),
    dateTime: (iso: string | null | undefined) => (iso ? formatDateTime(iso, l) : "—"),
    time: (iso: string | null | undefined) => (iso ? formatTime(iso, l) : "—"),
    // The API's display string uses Persian. Retain the advertised Tehran
    // appointment in English even when the browser is in another time zone.
    slot: (slot: { starts_at: string; display: string }) => {
      if (l === "fa" || !Number.isFinite(Date.parse(slot.starts_at))) return slot.display;
      return new Intl.DateTimeFormat("en-u-ca-persian", {
        timeZone: "Asia/Tehran",
        weekday: "short",
        year: "numeric",
        month: "short",
        day: "numeric",
        hour: "2-digit",
        minute: "2-digit",
        hourCycle: "h23",
      }).format(new Date(slot.starts_at));
    },
    digits: (value: string | number) => localizeDigits(value, l),
  };
}

export type Formatter = ReturnType<typeof formatter>;
