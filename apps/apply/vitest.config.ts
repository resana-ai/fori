import path from "node:path";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

/**
 * Unit tests only for what runs without a request: pure helpers, client components with the real
 * providers, the proxy and small route handlers. Pages and server actions (the phone code, the
 * application, the portal and the SMS links) run against the compose stack in Playwright (e2e/).
 */
export default defineConfig({
  plugins: [react()],
  resolve: { alias: { "@": path.resolve(import.meta.dirname, "src") } },
  test: {
    globals: true,
    projects: [
      {
        test: {
          name: "client",
          environment: "jsdom",
          setupFiles: ["./vitest.setup.ts"],
          include: ["src/**/*.test.{ts,tsx}"],
          exclude: ["src/**/*.server.test.ts"],
          // next-intl imports `next/server` without an extension, which Node's ESM loader refuses
          // and Next's bundler accepts: let Vite resolve it as Next would
          server: { deps: { inline: ["next-intl"] } },
        },
      },
      {
        // server modules import `server-only`, which resolves to nothing under React's server
        // condition, as in Next's server bundle
        ssr: { resolve: { conditions: ["react-server", "node", "import", "default"] } },
        test: {
          name: "server",
          environment: "node",
          include: ["src/**/*.server.test.ts"],
          server: { deps: { inline: ["server-only"] } },
        },
      },
    ],
    coverage: {
      provider: "v8",
      include: [
        "src/lib/form.ts",
        "src/mobile/dispatch.ts",
        "src/lib/apply-session.ts",
        "src/lib/format.ts",
        "src/lib/keep-internal.ts",
        "src/lib/paths.ts",
        "src/lib/env.ts",
        "src/lib/api/problem.ts",
        "src/proxy.ts",
        "src/app/api/healthz/route.ts",
        "src/app/api/vitals/route.ts",
      ],
      thresholds: { lines: 80, functions: 80, statements: 80, branches: 70 },
    },
  },
});
