import "server-only";
import { cookies, headers } from "next/headers";
import { connection } from "next/server";
import { getLocale } from "next-intl/server";
import createClient from "openapi-fetch";
import { DEVICE_COOKIE } from "../constants";
import { env } from "../env";
import type { paths } from "./schema";

/**
 * Typed client for fori-api's public endpoints (no staff token). The visitor's address is passed
 * on so the API's per-IP limits apply to people, not to this server.
 */
export async function api() {
  // The typed client's middleware assigns a per-request ID.
  await connection();
  const incoming = await headers();
  const forwarded = incoming.get("x-forwarded-for") ?? incoming.get("x-real-ip");
  const device = (await cookies()).get(DEVICE_COOKIE)?.value;
  const extra: Record<string, string> = { "Accept-Language": await getLocale() };
  if (forwarded) extra["X-Forwarded-For"] = forwarded;
  if (device) extra["X-Fori-Device"] = device;
  const client = createClient<paths>({ baseUrl: env().API_INTERNAL_URL, headers: extra });
  client.use({
    onResponse({ request, response }) {
      // Do not label an outage as a missing job or an expired SMS link. The
      // route's retry button may repeat a read, never a submitted application.
      if (request.method === "GET" && (response.status >= 500 || [408, 429].includes(response.status))) {
        throw new Error(`Public information unavailable (${response.status})`);
      }
    },
  });
  return client;
}

export { isProblem, type Problem, problemCode } from "./problem";
