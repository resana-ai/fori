import { afterEach, expect, it, vi } from "vitest";
import { api } from "./client";

vi.mock("next/headers", () => ({ headers: async () => new Headers(), cookies: async () => new Map() }));
vi.mock("next/server", () => ({ connection: async () => undefined }));
vi.mock("next-intl/server", () => ({ getLocale: async () => "en" }));

afterEach(() => vi.unstubAllGlobals());

it.each([408, 429, 503])("sends a temporary HTTP %i to the retry boundary", async (status) => {
  const fetch = vi.fn(async () => Response.json({ status }, { status }));
  vi.stubGlobal("fetch", fetch);
  const client = await api();
  await expect(client.GET("/v1/public/openings/{slug}", { params: { path: { slug: "review" } } })).rejects.toThrow(
    "Public information unavailable",
  );
  expect(fetch).toHaveBeenCalledTimes(1);
});

it("preserves a real missing opening", async () => {
  vi.stubGlobal("fetch", async () => Response.json({ status: 404 }, { status: 404 }));
  const result = await (await api()).GET("/v1/public/openings/{slug}", { params: { path: { slug: "gone" } } });
  expect(result.response.status).toBe(404);
});
