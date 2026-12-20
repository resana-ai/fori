const BASE = "http://app.invalid";
/** Outcome params of the previous form; a new redirect sets its own. */
const OUTCOMES = ["step", "error", "notice", "done"];

/**
 * A path inside this app in the visitor's language (Persian has no prefix) with fresh outcome params.
 * Forms send their own `back`, so anything that is not a path here ("//host", "/\\host", a full URL)
 * becomes the home page rather than an open redirect.
 */
export function localePath(locale: string, path: string, params: Record<string, string | undefined> = {}): string {
  let url = new URL(path, BASE);
  if (url.origin !== BASE || !path.startsWith("/")) url = new URL("/", BASE);
  for (const key of OUTCOMES) url.searchParams.delete(key);
  for (const [key, value] of Object.entries(params)) if (value) url.searchParams.set(key, value);
  const pathname = url.pathname.replace(/^\/+/, "/");
  const prefix = locale === "fa" ? "" : `/${locale}`;
  return `${prefix}${prefix && pathname === "/" ? "" : pathname}${url.search}`;
}
