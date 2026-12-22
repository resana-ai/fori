import "server-only";
import { cookies } from "next/headers";
import { api } from "./api/client";
import { SESSION_COOKIE } from "./constants";

export async function hasSession(): Promise<boolean> {
  return (await cookies()).has(SESSION_COOKIE);
}

export class ProfileCooldown extends Error {
  constructor(readonly retryAfter: string | null) {
    super("Please retry the profile read later");
  }
}

/** The signed-in user with organisations and permissions here, or null if the session is gone. */
export async function getMe() {
  const { data, response } = await (await api()).GET("/v1/me");
  if (response.status === 401) return null;
  if (response.status === 429) throw new ProfileCooldown(response.headers.get("retry-after"));
  if (!data) throw new Error(`Could not load the current user (${response.status})`);
  return data;
}

export type Me = NonNullable<Awaited<ReturnType<typeof getMe>>>;
