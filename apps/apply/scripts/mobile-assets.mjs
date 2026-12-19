import { build } from "esbuild";
import { readFile, mkdir, writeFile } from "node:fs/promises";
import { createRequire } from "node:module";
import path from "node:path";

// Keep this bundle independent from Next's hydrated pages. The same fonts,
// isometric engine and Jalali arithmetic are shared with the full workspace.
const require = createRequire(import.meta.url);
const directory = "public/mobile";
await mkdir(directory, { recursive: true });
await build({
  entryPoints: ["src/mobile/browser/entry.ts"],
  bundle: true,
  splitting: true,
  format: "esm",
  minify: true,
  target: "es2022",
  outdir: directory,
  chunkNames: "[name]-[hash]",
  legalComments: "linked",
});
const cssSources = [
  "@fontsource/sora/latin-400.css",
  "@fontsource/sora/latin-700.css",
  "@fontsource/vazirmatn/arabic-400.css",
  "@fontsource/vazirmatn/arabic-700.css",
];
const faces = await Promise.all(
  cssSources.map(async (source) => {
    const file = require.resolve(source);
    const css = await readFile(file, "utf8");
    // These packages supply both WOFF and WOFF2 in some releases. Use WOFF2 only.
    const woff = /url\(\.\/files\/([\w-]+\.woff2)\)/.exec(css)?.[1];
    if (!woff) throw new Error("No bundled WOFF2 for " + source);
    return css.replace(
      /src:[^;]+;/,
      "src:url('./" +
        path.relative(process.cwd(), path.resolve(path.dirname(file), "files", woff)) +
        "') format('woff2');",
    );
  }),
);
const art = await readFile(require.resolve("@resana/ui/iso.css"), "utf8");
const sceneStart = art.indexOf(".iso-scene {"),
  pins = art.indexOf(".iso-pin {");
if (sceneStart < 0 || pins <= sceneStart) throw new Error("Missing scene styles");
const theme = art.match(/:where\(:root\)\s*{[^}]+}/)?.[0];
if (!theme) throw new Error("Missing art colours");
const styles = await readFile("src/mobile/browser/entry.css", "utf8");
// Serve both weights of the interface language and one weight for occasional
// other-script names. One WOFF2 per secondary script saves 14–20 KB at entry.
for (const lang of ["fa", "en"]) {
  const selected = faces.filter((_, i) => i !== (lang === "fa" ? 1 : 3));
  await build({
    stdin: {
      contents: [...selected, theme, art.slice(sceneStart, pins), styles].join("\n"),
      resolveDir: process.cwd(),
      loader: "css",
    },
    bundle: true,
    minify: true,
    outfile: directory + "/entry-" + lang + ".css",
    loader: { ".woff2": "file" },
    assetNames: "[name]",
  });
}
for (const family of ["sora", "vazirmatn"]) {
  const pathToCss = require.resolve("@fontsource/" + family + "/index.css");
  const license = await readFile(path.join(path.dirname(pathToCss), "LICENSE"));
  await writeFile(directory + "/" + family + "-LICENSE.txt", license);
}
