import { strict as assert } from "node:assert";
import type { Page } from "@playwright/test";

/** Network body budgets from the public ad through the application receipt.
 * Measure before leaving each document, since a full form POST resets the
 * Resource Timing buffer. No response content or private URL is retained. */
export function applicationBudget(page: Page) {
  const steps = ["ad", "phone", "code", "answers", "receipt"] as const;
  const pages = new Map<number, number>();
  let index = 0;
  return async function capture(step: (typeof steps)[number]) {
    assert.equal(step, steps[index++]);
    await page.waitForLoadState("load");
    const { timeOrigin, bytes } = await page.evaluate(async () => {
      await document.fonts.ready;
      const entries = [
        ...performance.getEntriesByType("navigation"),
        ...performance.getEntriesByType("resource"),
      ] as PerformanceResourceTiming[];
      return {
        timeOrigin: performance.timeOrigin,
        bytes: entries.reduce((sum, entry) => sum + (entry.transferSize ? entry.encodedBodySize : 0), 0),
      };
    });
    assert(bytes > 0, "No transferred resources were recorded for " + step);
    // Same-document transitions include earlier resources in the current buffer.
    pages.set(timeOrigin, bytes);
    const total = [...pages.values()].reduce((sum, value) => sum + value, 0);
    const limit = step === "ad" ? 90_000 : 250_000;
    assert(total <= limit, step + " transferred " + total + " encoded bytes, budget " + limit);
    return total;
  };
}
