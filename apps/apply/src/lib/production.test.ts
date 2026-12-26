import { describe, expect, it } from "vitest";
import { checkProduction } from "./production";

describe("a production server", () => {
  const live = {
    ENVIRONMENT: "production",
    APP_URL: "https://product.example",
  };

  it("starts with its own secrets and a public address", () => {
    expect(() => checkProduction(live)).not.toThrow();
  });

  it("does not start on a local or plain address", () => {
    for (const bad of [undefined, "http://localhost:3000", "http://product.example"]) {
      expect(() => checkProduction({ ...live, APP_URL: bad })).toThrow("APP_URL");
    }
  });

  it("leaves a build and a local run alone", () => {
    const build = { NEXT_PHASE: "phase-production-build", ENVIRONMENT: "production" };
    expect(() => checkProduction(build)).not.toThrow();
    const local = { NODE_ENV: "production", APP_URL: "http://localhost:3000" };
    expect(() => checkProduction(local)).not.toThrow();
    expect(() => checkProduction({ NODE_ENV: "development" })).not.toThrow();
  });
});
