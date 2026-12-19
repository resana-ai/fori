import path from "node:path";
import { createHash } from "node:crypto";
import { themeScript } from "@resana/ui/theme-script";
import type { NextConfig } from "next";
import createNextIntlPlugin from "next-intl/plugin";

const withNextIntl = createNextIntlPlugin("./src/i18n/request.ts");

// Next applies configured headers before the route's Response. Put the
// document-only policy here so that it also protects pre-hydration form posts.
// The interactive upload and offer pages still use Next's own script loader.
const documentPaths = ["", "/en", "/fa"].flatMap((prefix) =>
  ["", "/j/:slug", "/j/:slug/apply", "/apply/:slug", "/b/:code", "/me/:token", "/me/:token/fix"].map(
    (path) => prefix + path || "/",
  ),
);
const themeHash = createHash("sha256").update(themeScript).digest("base64");
const documentPolicy = {
  "referrer-policy": "strict-origin",
  "content-security-policy": [
    "default-src 'self'",
    "base-uri 'none'",
    "object-src 'none'",
    "frame-ancestors 'none'",
    "form-action 'self'",
    "img-src 'self' data:",
    "script-src 'self' 'sha256-" + themeHash + "'",
  ].join("; "),
};

const config: NextConfig = {
  // Keep numeric loopback origins intact so locale rewrites stay in this server.
  skipProxyUrlNormalize: true,
  output: "standalone", // small runtime image
  outputFileTracingRoot: path.join(import.meta.dirname, "../.."),
  transpilePackages: ["@resana/ui"],
  reactCompiler: true,
  // A personal invitation or application must return its usable form in the
  // initial document, even when the applicant's browser cannot run scripts.
  typedRoutes: true,
  poweredByHeader: false,
  images: { formats: ["image/avif", "image/webp"] },
  // document photos and PDFs go through a server action on their way to Core files
  experimental: { serverActions: { bodySizeLimit: "12mb" } },
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "Strict-Transport-Security", value: "max-age=31536000" },
          { key: "Content-Security-Policy", value: "frame-ancestors 'none'; object-src 'none'; base-uri 'self'" },
          { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
          { key: "Permissions-Policy", value: "camera=(), geolocation=(), microphone=()" },
          { key: "X-Frame-Options", value: "DENY" },
        ],
      },
      ...documentPaths.map((source) => ({
        source,
        headers: Object.entries(documentPolicy).map(([key, value]) => ({ key, value })),
      })),
    ];
  },
};

export default withNextIntl(config);
