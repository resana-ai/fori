import { fireEvent } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { renderUI } from "@/test/intl";
import { ShiftQueue } from "./queue";

// Freeze the router snapshot to simulate several changes before Next renders the new URL.
vi.mock(import("next/navigation"), async (importOriginal) => ({
  ...(await importOriginal()),
  useSearchParams: () => new URLSearchParams() as ReturnType<typeof import("next/navigation").useSearchParams>,
}));

it("preserves a shift while another filter changes before the router catches up", () => {
  window.history.replaceState(null, "", "/today?unrelated=ignored");
  const { container } = renderUI(<ShiftQueue slots={[]} />, "en");
  const change = (name: string, value: string) =>
    fireEvent.change(container.querySelector(`select[name="${name}"]`)!, { target: { value } });
  change("shift", "morning");
  change("kind", "group_interview");
  change("queue", "call");
  expect(location.search).toBe("?shift=morning&kind=group_interview&queue=call");
  change("queue", "");
  expect(location.search).toBe("?shift=morning&kind=group_interview");
});
