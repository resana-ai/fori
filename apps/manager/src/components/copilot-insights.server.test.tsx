import { afterEach, describe, expect, it, vi } from "vitest";

// The server project uses the react-server condition. The launcher itself runs in the client suite.
vi.mock("@/components/copilot-launcher", () => ({ CopilotLauncher: () => null }));
vi.mock("next/headers", () => ({
  cookies: async () => ({ get: (name: string) => (name === "fori_session" ? { value: "token-1" } : undefined) }),
}));
vi.mock("@/lib/session", () => ({
  getMe: async () => ({
    org_id: "org_06H5K1P585V259SWNFDK6AWE3R",
    installed: true,
    orgs: [{ id: "org_06H5K1P585V259SWNFDK6AWE3R" }],
  }),
}));
vi.mock("@/lib/api/client", () => ({ api: async () => ({ GET: async () => ({ data: { mcp_enabled: false } }) }) }));

import { CopilotInsights, sanitize } from "@/components/copilot-insights";

/** Every string a server component puts in its element tree (text and props such as href). */
function strings(node: unknown, found: string[] = []): string[] {
  if (typeof node === "string") found.push(node);
  else if (Array.isArray(node)) for (const child of node) strings(child, found);
  else if (node && typeof node === "object" && "props" in node) {
    for (const value of Object.values((node as { props: Record<string, unknown> }).props)) strings(value, found);
  }
  return found;
}

const BRIEFING = {
  headline: "Two new hires start next week.",
  items: [
    {
      title: "Finish Arman's documents",
      detail: "His ID card is missing.",
      goal: "Remind Arman to upload his ID card",
    },
    { title: "", detail: "no title", goal: "skipped" },
  ],
};

describe("CopilotInsights", () => {
  afterEach(() => {
    vi.unstubAllEnvs();
    vi.unstubAllGlobals();
  });

  it("keeps only complete suggestions", () => {
    const clean = sanitize(BRIEFING);
    expect(clean?.items).toHaveLength(1);
    expect(sanitize({ headline: "", items: [] })).toBeNull();
    expect(sanitize("nope")).toBeNull();
  });

  it("offers a review even if no branch tools are enabled", async () => {
    vi.stubEnv("RESANA_HIRE_COPILOT_URL", "https://core.example.com/copilot");
    const element = await CopilotInsights({ product: "fori", locale: "en" });
    expect(element?.props).toMatchObject({
      dashboard: true,
      base: "https://core.example.com/copilot",
      org: "org_06H5K1P585V259SWNFDK6AWE3R",
      items: [],
    });
  });

  it("asks Core for this product's briefing as the person and lists the next steps", async () => {
    vi.stubEnv("RESANA_COPILOT_URL", "https://core.example.com/copilot");
    vi.stubEnv("RESANA_CORE_URL", "https://core.example.com");
    vi.stubEnv("LEGACY_CORE_INTEGRATIONS", "true");
    const fetcher = vi.fn().mockResolvedValue(new Response(JSON.stringify(BRIEFING), { status: 200 }));
    vi.stubGlobal("fetch", fetcher);
    const html = strings(await CopilotInsights({ product: "fori", locale: "en" })).join("\n");
    const [url, init] = fetcher.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("https://core.example.com/platform/v1/copilot/briefing?product=fori&locale=en");
    expect((init.headers as Record<string, string>).Authorization).toBe("Bearer token-1");
    expect((init.headers as Record<string, string>)["X-Resana-Org"]).toBe("org_06H5K1P585V259SWNFDK6AWE3R");
    expect(html).toContain("Copilot briefing");
    expect(html).toContain("Two new hires start next week.");
    expect(html).toContain("Finish Arman's documents");
    expect(html).not.toContain("goal=");
  });

  it("stays away outside the stack or when Core has nothing to say", async () => {
    expect(await CopilotInsights({ product: "fori", locale: "fa" })).toBeNull();
    vi.stubEnv("RESANA_COPILOT_URL", "https://core.example.com/copilot");
    vi.stubEnv("RESANA_CORE_URL", "https://core.example.com");
    vi.stubEnv("LEGACY_CORE_INTEGRATIONS", "true");
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("{}", { status: 503 })));
    expect(await CopilotInsights({ product: "fori", locale: "fa" })).toBeNull();
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new Error("timeout")));
    expect(await CopilotInsights({ product: "fori", locale: "fa" })).toBeNull();
  });
});
