import { screen } from "@testing-library/react";
import { expect, it } from "vitest";
import { MESSAGES, renderUI } from "@/test/intl";
import { ReviewProgress } from "./review-progress";

for (const locale of ["fa", "en"] as const) {
  const text = MESSAGES[locale].agentActions;
  for (const scenario of [
    { count: 0, mine: false, eligible: true, detail: text.firstHelp },
    { count: 1, mine: true, eligible: true, detail: text.recorded },
    { count: 1, mine: false, eligible: true, detail: text.finalHelp },
    { count: 1, mine: false, eligible: false, detail: text.reviewAdmins },
  ]) {
    it(locale + " · " + scenario.detail, () => {
      renderUI(<ReviewProgress {...scenario} />, locale);
      const progress = screen.getByRole("status");
      expect(progress).toHaveTextContent(scenario.detail);
      expect(progress).toHaveTextContent(text.localOnly);
      expect(progress).not.toHaveTextContent(text.done);
    });
  }
}
