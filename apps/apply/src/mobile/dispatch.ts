import "server-only";
import { AsyncLocalStorage } from "node:async_hooks";
import { redirect } from "next/navigation";
import { applicationTarget } from "@/lib/apply-session";
import { env } from "@/lib/env";

/** Native form posts end in a 303 so reloads repeat a read. Other pages still
 * call the same operations through Next Server Actions and use Next redirects. */
const documentRequest = new AsyncLocalStorage<boolean>();

export class Destination {
  constructor(readonly path: string) {}
}

export function go(path: string): never {
  if (documentRequest.getStore()) throw new Destination(path);
  redirect(path);
}

export function forDocument<T>(render: () => Promise<T>) {
  return documentRequest.run(true, render);
}

export type Params = { locale: string; slug?: string; token?: string };
export type Screen = "ad" | "apply" | "home" | "portal" | "fix";
const MAX_FORM_BYTES = 32_768;

/** No uploads on these pages. Do not trust Host or X-Forwarded-Host for the
 * public origin. Enforce the byte cap even with no Content-Length header. */
export async function parseForm(request: Request, area: Screen, params: Params) {
  const site = request.headers.get("sec-fetch-site");
  if (
    request.method !== "POST" ||
    request.headers.get("origin") !== new URL(env().APP_URL).origin ||
    (site && site !== "same-origin") ||
    request.headers.get("content-type")?.split(";")[0]?.trim().toLowerCase() !== "application/x-www-form-urlencoded" ||
    Number(request.headers.get("content-length")) > MAX_FORM_BYTES ||
    !request.body
  )
    return;
  const reader = request.body.getReader();
  const decoder = new TextDecoder();
  let size = 0;
  let content = "";
  try {
    for (;;) {
      const part = await reader.read();
      if (part.done) break;
      size += part.value.byteLength;
      if (size > MAX_FORM_BYTES) {
        await reader.cancel();
        return;
      }
      content += decoder.decode(part.value, { stream: true });
    }
  } finally {
    reader.releaseLock();
  }
  const form = new FormData();
  for (const [key, value] of new URLSearchParams(content + decoder.decode())) {
    if (form.has(key) && key !== "branch_prefs" && key !== "shifts") return;
    form.append(key, value);
  }
  const op = String(form.get("_op") ?? "");
  const purpose = form.get("purpose");
  switch (area) {
    case "home":
      if (purpose !== "portal" || form.get("back") !== "/") return;
      break;
    case "apply":
      if (!params.slug || applicationTarget(String(form.get("back")))?.slug !== params.slug) return;
      if (op !== "submitApplication" && purpose !== "apply") return;
      break;
    case "portal":
    case "fix":
      if (!params.token || form.get("token") !== params.token) return;
      break;
    default:
      return;
  }
  return { form, op };
}
