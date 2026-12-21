"use client";

import { DatePicker } from "@resana/ui/date-picker";
import { localizeDigits } from "@resana/ui/format";
import { NativeSelect } from "@resana/ui/select";
import { useLocale } from "next-intl";
import { type ComponentProps, useState } from "react";

const HOURS = Array.from({ length: 24 }, (_, i) => String(i).padStart(2, "0"));
const MINUTES = Array.from({ length: 12 }, (_, i) => String(i * 5).padStart(2, "0"));
const TEXT = { fa: { hour: "ساعت", minute: "دقیقه" }, en: { hour: "Hour", minute: "Minute" } };

type Wiring = Pick<ComponentProps<typeof DatePicker>, "id" | "aria-describedby" | "aria-invalid" | "aria-required">;

/** The Persian date picker as a plain form field: a hidden input carries the ISO date. */
export function DateField({
  defaultValue,
  ...props
}: Wiring & { name: string; defaultValue?: string; min?: string; clearable?: boolean }) {
  const [value, setValue] = useState<string | null>(defaultValue ?? null);
  return <DatePicker {...props} value={value} onChange={setValue} />;
}

/** A 24-hour time in five-minute steps; a hidden input carries "HH:MM", or nothing when unset. */
export function TimeField({
  name,
  defaultValue = "",
  required,
  id,
  ...wiring
}: Wiring & { name: string; defaultValue?: string; required?: boolean }) {
  const locale = useLocale() === "en" ? "en" : "fa";
  const text = TEXT[locale];
  const [[hour, minute], setTime] = useState(() => {
    const [h = "", m = ""] = defaultValue.split(":");
    return [h, m] as const;
  });
  const minutes = minute && !MINUTES.includes(minute) ? [...MINUTES, minute].sort() : MINUTES;
  return (
    <div dir="ltr" className="grid grid-cols-[1fr_auto_1fr] items-center gap-1.5">
      <NativeSelect
        {...wiring}
        id={id}
        title={text.hour}
        required={required}
        value={hour}
        onChange={(e) => setTime([e.target.value, e.target.value ? minute || "00" : ""])}
      >
        {required ? null : <option value="">—</option>}
        {HOURS.map((h) => (
          <option key={h} value={h}>
            {localizeDigits(h, locale)}
          </option>
        ))}
      </NativeSelect>
      <span aria-hidden className="text-muted">
        :
      </span>
      <NativeSelect
        aria-label={text.minute}
        disabled={!hour}
        value={minute}
        onChange={(e) => setTime([hour, e.target.value])}
      >
        {hour ? null : <option value="">—</option>}
        {minutes.map((m) => (
          <option key={m} value={m}>
            {localizeDigits(m, locale)}
          </option>
        ))}
      </NativeSelect>
      <input type="hidden" name={name} value={hour ? `${hour}:${minute}` : ""} />
    </div>
  );
}
