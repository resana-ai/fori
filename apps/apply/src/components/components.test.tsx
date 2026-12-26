import { fireEvent, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import ErrorPage from "@/app/[locale]/error";
import { renderUI } from "@/test/intl";
import { TokenFields } from "./expired";
import { param } from "./notice";

// The server components (notices, phone steps, expired links, the device check, language and
// brand) render inside real pages in the end-to-end tests (e2e/), against the compose stack.
describe("small pieces", () => {
  it("reads the first value of a search param", () => {
    expect(param({ a: ["x", "y"], b: "", c: "z" }, "a")).toBe("x");
    expect(param({ b: "" }, "b")).toBeUndefined();
    expect(param({ c: "z" }, "c")).toBe("z");
  });

  it("sends a fresh idempotency key with every token form", () => {
    const { container } = renderUI(<TokenFields token="tok" />);
    expect(container.querySelector("input[name=token]")).toHaveValue("tok");
    const key = container.querySelector("input[name=_idem]")?.getAttribute("value");
    expect(key).toMatch(/^[0-9a-f-]{36}$/);
    const again = renderUI(<TokenFields token="tok" />).container;
    expect(again.querySelector("input[name=_idem]")?.getAttribute("value")).not.toBe(key);
  });

  it("offers a retry on errors, with the error's reference", () => {
    let retried = 0;
    renderUI(<ErrorPage error={Object.assign(new Error("boom"), { digest: "d1" })} retry={() => retried++} />);
    fireEvent.click(screen.getByRole("button", { name: "امتحان دوباره" }));
    expect(retried).toBe(1);
    expect(screen.getByText("d1")).toBeInTheDocument();
  });
});
