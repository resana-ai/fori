import { afterAll, beforeAll, describe, expect, it } from "vitest";

const before = process.env.API_INTERNAL_URL;
beforeAll(() => {
  process.env.API_INTERNAL_URL = "http://fori-api:8000";
});
afterAll(() => {
  if (before === undefined) delete process.env.API_INTERNAL_URL;
  else process.env.API_INTERNAL_URL = before;
});

describe("env", () => {
  it("validates the server settings once, with defaults", async () => {
    const { env } = await import("./env");
    expect(env().API_INTERNAL_URL).toBe("http://fori-api:8000");
    expect(env().APP_URL).toBe("http://localhost:3000");
    process.env.API_INTERNAL_URL = "http://elsewhere:8000";
    expect(env().API_INTERNAL_URL).toBe("http://fori-api:8000"); // read once
  });
});
