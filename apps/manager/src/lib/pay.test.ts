import { describe, expect, it } from "vitest";
import en from "@/i18n/messages/en.json";
import fa from "@/i18n/messages/fa.json";
import { formatter } from "./format";
import { payLine, type PayWords } from "./pay";

function words(block: typeof en.payLine): PayWords {
  return (key, values = {}) => {
    const text = key.split(".").reduce<unknown>((node, part) => (node as Record<string, unknown>)[part], block);
    return Object.entries(values).reduce((line, [name, value]) => line.replace(`{${name}}`, value), String(text));
  };
}

describe("payLine", () => {
  it("writes a range with the period and the insurance in English", () => {
    const pay = {
      min: { amount: 150_000_000 },
      max: { amount: 190_000_000 },
      period: "monthly",
      insurance: true,
    } as const;
    expect(payLine(pay, formatter("en"), words(en.payLine))).toBe(
      "15,000,000 to 19,000,000 Toman per month, with insurance",
    );
  });

  it("writes one amount when there is no range, and says when there is no insurance", () => {
    const pay = { min: { amount: 900_000 }, max: null, period: "hourly", insurance: false } as const;
    expect(payLine(pay, formatter("en"), words(en.payLine))).toBe("90,000 Toman per hour, without insurance");
    expect(payLine({ ...pay, max: { amount: 900_000 } }, formatter("en"), words(en.payLine))).toBe(
      "90,000 Toman per hour, without insurance",
    );
  });

  it("keeps Persian digits and the Persian comma in Persian", () => {
    const pay = {
      min: { amount: 150_000_000 },
      max: { amount: 190_000_000 },
      period: "daily",
      insurance: true,
    } as const;
    expect(payLine(pay, formatter("fa"), words(fa.payLine))).toBe("۱۵٬۰۰۰٬۰۰۰ تا ۱۹٬۰۰۰٬۰۰۰ تومان روزانه، با بیمه");
  });

  it("joins a short list with the comma of the language", () => {
    expect(formatter("en").list(["Tehran", null, "Sadeghieh"])).toBe("Tehran, Sadeghieh");
    expect(formatter("fa").list(["تهران", "صادقیه", ""])).toBe("تهران، صادقیه");
  });
});
