import { afterEach, describe, expect, it, vi } from "vitest";
import { copilotUrl, legacyCore } from "@/lib/copilot";

describe("copilotUrl", () => {
  afterEach(() => {
    vi.unstubAllEnvs();
  });

  it("is null outside the Resana Hire Stack", () => {
    vi.stubEnv("RESANA_COPILOT_URL", "");
    expect(copilotUrl()).toBeNull();
  });

  it("ignores an address that is not http(s)", () => {
    vi.stubEnv("RESANA_COPILOT_URL", "javascript:alert(1)");
    expect(copilotUrl()).toBeNull();
  });

  it("returns Core's copilot address on the stack", () => {
    vi.stubEnv("RESANA_COPILOT_URL", "https://core.example.com/copilot");
    expect(copilotUrl()).toBe("https://core.example.com/copilot");
  });
});

describe("the old Core's integrations", () => {
  afterEach(() => {
    vi.unstubAllEnvs();
  });

  it("are off unless LEGACY_CORE_INTEGRATIONS is set", () => {
    vi.stubEnv("RESANA_COPILOT_URL", "https://core.example.com/copilot");
    vi.stubEnv("LEGACY_CORE_INTEGRATIONS", "");
    expect(legacyCore()).toBe(false);
    expect(copilotUrl()).toBe("https://core.example.com/copilot");
  });

  it("are on once set", () => {
    vi.stubEnv("RESANA_COPILOT_URL", "https://core.example.com/copilot");
    vi.stubEnv("LEGACY_CORE_INTEGRATIONS", "true");
    expect(legacyCore()).toBe(true);
  });
});

describe("copilotDock", () => {
  afterEach(() => {
    vi.unstubAllEnvs();
    vi.resetModules();
  });

  it.each([
    ["https://core.example.com/copilot", "openid core.ai:use core.agents:write", true],
    ["https://core.example.com/copilot", "openid core.ai:use", false],
    ["", "openid core.ai:use core.agents:write", false],
  ])("with %s and %s is %s", async (url, scopes, on) => {
    vi.stubEnv("RESANA_COPILOT_URL", url);
    vi.stubEnv("OIDC_SCOPES", scopes);
    vi.resetModules();
    const { copilotDock } = await import("@/lib/copilot");
    expect(copilotDock()).toBe(on);
  });
});
