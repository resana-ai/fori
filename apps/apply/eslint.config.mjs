import { nextConfig } from "@fori/ts-config/eslint";

const config = [
  ...nextConfig({ ignores: ["public/mobile/**"] }),
  {
    // Route handlers send standard HTML. Next's React document and link components
    // require a React tree and cannot be used to write a Response.
    files: ["src/mobile/render.tsx"],
    rules: {
      "@next/next/no-head-element": "off",
      "@next/next/no-html-link-for-pages": "off",
      "@next/next/no-css-tags": "off",
      "@next/next/no-img-element": "off",
    },
  },
];

export default config;
