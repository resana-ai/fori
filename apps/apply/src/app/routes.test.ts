import { describe, expect, it } from "vitest";
import { GET } from "./api/healthz/route";
import { POST } from "./api/vitals/route";
import manifest from "./manifest";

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

const vital = (body: unknown) =>
  POST(new Request("http://localhost/api/vitals", { method: "POST", body: JSON.stringify(body) }));

describe("routes", () => {
  it("answers health checks and keeps Web Vitals in our own logs", async () => {
    expect(await GET().json()).toEqual({ status: "ok" });
    const lines = await logged(async () => {
      expect((await vital({ name: "LCP", value: 1200, route: "/j/[slug]" })).status).toBe(204);
      expect((await vital({ name: "nope" })).status).toBe(204);
    });
    expect(lines).toHaveLength(1);
    expect(JSON.parse(lines[0] ?? "{}")).toMatchObject({ service: "fori-apply", name: "LCP", value: 1200 });
    expect(manifest().name).toBeTruthy();
  });
});
