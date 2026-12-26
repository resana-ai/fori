import { describe, expect, it } from "vitest";
import { GET } from "./api/healthz/route";
import { POST } from "./api/vitals/route";

/** What the route writes to its log, as JSON lines (the OTel collector scrapes them). */
async function logged(run: () => Promise<unknown>): Promise<string[]> {
  const lines: string[] = [];
  const write = console.log;
  console.log = (line: string) => lines.push(line);
  try {
    await run();
  } finally {
    console.log = write;
  }
  return lines;
}

const vital = (body: string) => POST(new Request("http://x/api/vitals", { method: "POST", body }));

describe("small route handlers", () => {
  it("reports health", async () => {
    expect(await GET().json()).toEqual({ status: "ok" });
  });

  it("keeps valid Web Vitals in our own logs and ignores junk", async () => {
    const lines = await logged(async () => {
      expect((await vital(JSON.stringify({ name: "LCP", value: 1200, route: "/" }))).status).toBe(204);
      expect((await vital("nope")).status).toBe(204);
      expect((await vital(JSON.stringify({ name: "LCP", value: -1, route: "/" }))).status).toBe(204);
    });
    expect(lines).toHaveLength(1);
    expect(JSON.parse(lines[0] ?? "{}")).toEqual({
      event: "web_vital",
      service: "fori-manager",
      name: "LCP",
      value: 1200,
      route: "/",
    });
  });
});
