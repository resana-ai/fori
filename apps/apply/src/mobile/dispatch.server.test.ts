import { expect, it, vi } from "vitest";
import { Destination, forDocument, go, parseForm, type Screen } from "./dispatch";
import { redirect } from "next/navigation";

vi.mock("next/navigation", () => ({
  redirect: vi.fn(() => {
    throw new Error("ordinary navigation");
  }),
}));
vi.mock("@/lib/env", () => ({ env: () => ({ APP_URL: "https://apply.example.test/" }) }));

const slug = "stores";
const token = "candidate";
const params = { locale: "en", slug, token };
const origin = "https://apply.example.test";
const formType = "application/x-www-form-urlencoded; charset=UTF-8";
const apply = { _op: "verifyCode", purpose: "apply", back: "/j/stores/apply?t=team" };
function request(data: Record<string, string> | URLSearchParams, headers: Record<string, string> = {}) {
  return new Request(origin, {
    method: "POST",
    body: new URLSearchParams(data),
    headers: { "content-type": formType, origin, ...headers },
  });
}
function parse(data: Record<string, string>, screen: Screen = "apply") {
  return parseForm(request(data), screen, params);
}

it("keeps repeated shift and branch choices, but never duplicate destinations or commands", async () => {
  const fields = new URLSearchParams({ ...apply, _op: "submitApplication", name: "مثال" });
  for (const key of ["shifts", "branch_prefs"]) for (const value of ["a", "b"]) fields.append(key, value);
  const result = await parseForm(request(fields), "apply", params);
  expect(result?.form.get("name")).toBe("مثال");
  expect(result?.form.getAll("branch_prefs")).toEqual(["a", "b"]);
  expect(result?.form.getAll("shifts")).toEqual(["a", "b"]);
  fields.append("_op", "sendCode");
  expect(await parseForm(request(fields), "apply", params)).toBeUndefined();
  fields.delete("_op");
  fields.append("back", apply.back);
  expect(await parseForm(request(fields), "apply", params)).toBeUndefined();
});

it("only accepts a matching route and purpose", async () => {
  expect((await parse(apply))?.op).toBe("verifyCode");
  expect(await parse({ ...apply, back: "/j/other/apply" })).toBeUndefined();
  expect(await parse({ ...apply, purpose: "portal" })).toBeUndefined();
  expect(await parse({ ...apply, purpose: "portal", back: "/" }, "home")).toBeDefined();
  expect(await parse(apply, "home")).toBeUndefined();
  expect(await parse(apply, "ad")).toBeUndefined();
  for (const screen of ["portal", "fix"] as const) {
    expect(await parse({ token }, screen)).toBeDefined();
    expect(await parse({ token: "another" }, screen)).toBeUndefined();
  }
});

it.each<Record<string, string>>([
  { origin: "https://elsewhere.example.test" },
  { origin: "" },
  { "sec-fetch-site": "same-site" },
  { "content-type": "text/plain" },
  { "content-length": "70000" },
])("checks configured origin, fetch metadata and encoding", async (headers) => {
  expect(await parseForm(request(apply, headers), "apply", params)).toBeUndefined();
});

it("enforces bytes as read, even without a declared length", async () => {
  expect(await parseForm(request({ ...apply, name: "ی".repeat(6000) }), "apply", params)).toBeUndefined();
  expect(await parseForm(new Request(origin), "apply", params)).toBeUndefined();
  expect(await parseForm(request(apply, { "sec-fetch-site": "same-origin" }), "apply", params)).toBeDefined();
});

it("uses document redirects exclusively within the request, including awaited work", async () => {
  const response = forDocument(async () => {
    await Promise.resolve();
    go("/en?step=phone");
  });
  expect(() => go("/en")).toThrow("ordinary navigation");
  await expect(response).rejects.toEqual(new Destination("/en?step=phone"));
  expect(redirect).toHaveBeenCalledTimes(1);
});
