import { expect, it } from "vitest";
import { directoryReview, launchUrl } from "@/lib/copilot-launcher";

const base = "https://accounts.example/copilot";
const org = "org_06H5K1P585V259SWNFDK6AWE3R";
const subject = "br_06H5K1GFN5TBK1MTNVRA5BD9V0";

it("prefills a verified workspace for branch guidance without any personal fields", () => {
  const result = new URL(directoryReview(base, org, "en")!);
  expect(Object.fromEntries(result.searchParams)).toEqual({
    org,
    lang: "en",
    playbook: "fori_branches",
    guidance: "actions",
  });
  expect(directoryReview(base + "?goal=contact", org, "fa")).toBeNull();
  expect(directoryReview(base, "org_bob@example.com", "fa")).toBeNull();
});

it("prefills a user-reviewed playbook with context visible only in the fragment", () => {
  const url = new URL(launchUrl(base, org, subject, "fa")!);
  expect(url.origin + url.pathname).toBe(base);
  expect(Object.fromEntries(url.searchParams)).toEqual({ lang: "fa", org, playbook: "fori_branch" });
  expect(Object.fromEntries(new URLSearchParams(url.hash.slice(1)))).toEqual({ branch_id: subject });
});

it("omits a launch for missing settings, unsafe protocols or unrelated organizations", () => {
  for (const url of [
    undefined,
    "",
    "invalid",
    "javascript:alert(1)",
    "http://public.example/copilot",
    "https://n:p@a.example/copilot",
    base + "?goal=x",
    base + "#job=other",
    base + "/other",
  ]) {
    expect(launchUrl(url, org, subject, "fa")).toBeNull();
  }
  for (const id of [null, undefined, "", "biz_06H5K1P585V259SWNFDK6AWE3R", "org_bob@example.com"]) {
    expect(launchUrl(base, id, subject, "en")).toBeNull();
  }
});

it("does not send contact details or arbitrary record IDs", () => {
  for (const id of [
    "",
    "app_06H5K1GFN5TBK1MTNVRA5BD9V0",
    "owner@example.com",
    "۰۹۱۲۳۴۵۶۷۸۹",
    "0123456789",
    "https://example.com",
    subject + "&goal=send",
    "a".repeat(101),
  ]) {
    expect(launchUrl(base, org, id, "en")).toBeNull();
  }
});
