import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { latin } from "@/lib/form";
import { formatter } from "@/lib/format";
import { MESSAGES, renderUI } from "@/test/intl";
import { Status } from "./status";

describe("statuses and numbers", () => {
  it("statuses read in Persian, and an unknown one as it came", () => {
    renderUI(<Status value="no_show" />);
    expect(screen.getByText(MESSAGES.fa.status.no_show)).toBeInTheDocument();
    renderUI(<Status value="something_new" />);
    expect(screen.getByText("something_new")).toBeInTheDocument();
  });

  it("formats Persian digits, Toman and Latin input", () => {
    const f = formatter("fa");
    expect(f.number(1234)).toBe("۱٬۲۳۴");
    expect(f.money({ amount: 150_000_000 })).toContain("۱۵٬۰۰۰٬۰۰۰");
    expect(f.date(null)).toBe("—");
    expect(f.percent(null)).toBe("—");
    expect(formatter("en").digits("12:30")).toBe("12:30");
    expect(latin("۱۵٬۰۰۰ ٬۰۰۰")).toBe("15000000");
  });
});
