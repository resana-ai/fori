import { describe, expect, it } from "vitest";
import { localePath } from "./paths";

describe("localePath", () => {
  it("prefixes English and leaves Persian bare", () => {
    expect(localePath("fa", "/me/abc")).toBe("/me/abc");
    expect(localePath("en", "/me/abc")).toBe("/en/me/abc");
    expect(localePath("en", "/")).toBe("/en");
    expect(localePath("fa", "/")).toBe("/");
  });

  it("merges params into an existing query and drops the last outcome", () => {
    expect(localePath("fa", "/j/x/apply?t=AB&error=otp_invalid", { step: "code" })).toBe("/j/x/apply?t=AB&step=code");
    expect(localePath("en", "/c/tok?step=reschedule", { done: "coming", error: undefined })).toBe(
      "/en/c/tok?done=coming",
    );
  });

  it("never leaves the app", () => {
    for (const evil of ["//evil.example/x", "/\\evil.example", "https://evil.example", "evil", "/a/..//evil.example"]) {
      const out = localePath("fa", evil);
      expect(out.startsWith("//")).toBe(false);
      expect(out).not.toContain("evil.example/");
    }
    expect(localePath("fa", "https://evil.example")).toBe("/");
  });
});
