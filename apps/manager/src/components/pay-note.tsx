"use client";

import { Coins, TriangleAlert } from "lucide-react";
import { useLocale } from "next-intl";
import { useEffect, useRef, useState } from "react";
import { payProblem, type PayPeriod, readToman, tomanWords } from "@/lib/toman";

const PROBLEM = {
  order: { fa: "حداقل از حداکثر بیشتر است.", en: "The minimum is more than the maximum." },
  low: {
    fa: "این مبلغ خیلی کم است. مبلغ را کامل و به تومان بنویسید؛ مثلاً ۲۵ میلیون تومان یعنی ۲۵۰۰۰۰۰۰.",
    en: "This is very low. Write the full amount in toman: 25 million toman is 25000000.",
  },
  high: {
    fa: "این مبلغ خیلی زیاد است. شاید به ریال نوشته شده باشد. اگر درست است، ادامه دهید.",
    en: "This is very high. It may be in rials. If it is right, carry on.",
  },
} as const;

type Checked = Exclude<PayPeriod, "none">;
const KINDS: Record<string, Checked> = { monthly: "month", daily: "day", hourly: "hour" };

/** Says the typed amount in words and warns about an unlikely one. It never stops the form. */
export function PayNote({ low, high, period }: { low: string; high: string; period: string }) {
  const locale = useLocale() === "fa" ? "fa" : "en";
  const place = useRef<HTMLDivElement>(null);
  const [typed, setTyped] = useState({ from: 0, to: 0, kind: "month" as Checked });

  useEffect(() => {
    const form = place.current?.closest("form");
    if (!form) return;
    const read = () => {
      const data = new FormData(form);
      setTyped({
        from: readToman(String(data.get(low) ?? "")),
        to: readToman(String(data.get(high) ?? "")),
        kind: KINDS[String(data.get(period))] ?? "month",
      });
    };
    read();
    form.addEventListener("input", read);
    form.addEventListener("change", read);
    return () => {
      form.removeEventListener("input", read);
      form.removeEventListener("change", read);
    };
  }, [low, high, period]);

  const { from, to, kind } = typed;
  const problem = from || to ? payProblem(from, to, kind) : null;
  return (
    <div ref={place} aria-live="polite" className="flex flex-col gap-1 text-sm md:col-span-4">
      {from || to ? (
        <p className="flex items-center gap-2 text-muted">
          <Coins className="size-4 shrink-0" aria-hidden />
          {tomanWords(from, to || from, locale, kind)}
        </p>
      ) : null}
      {problem ? (
        <p className="flex items-start gap-2 font-medium">
          <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
          {PROBLEM[problem][locale]}
        </p>
      ) : null}
    </div>
  );
}
