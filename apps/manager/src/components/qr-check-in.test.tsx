import { describe, expect, it } from "vitest";
import { renderUI } from "@/test/intl";
import { QrCheckIn } from "./qr-check-in";

// Scanning needs a camera and the browser's BarcodeDetector; the four-digit code and the
// check-in buttons are the way in everywhere else (e2e/flows.spec.ts runs them on the real stack).
describe("QrCheckIn", () => {
  it("stays hidden where the browser cannot scan", () => {
    const { container } = renderUI(<QrCheckIn slotId="slt_1" action={async () => ({ ok: true })} />);
    expect(container).toBeEmptyDOMElement();
  });
});
