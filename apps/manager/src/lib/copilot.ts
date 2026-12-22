import "server-only";
import { copilotEndpoint } from "./copilot-launcher";
import { env } from "./env";

/**
 * Core's copilot address on the Resana Hire Stack, or null when the product runs on its own.
 * Read at request time, never baked into the build; anything that is not http(s) is ignored.
 */
export function copilotUrl(): string | null {
  const base = process.env.RESANA_COPILOT_URL;
  return copilotEndpoint(base) ?? null;
}

/**
 * The old Core's (`kadr_platform`) integrations: the browser companion, the company's colours and
 * the Copilot's briefing, which Resana Core v2 does not have. Off unless
 * `LEGACY_CORE_INTEGRATIONS` is set, as for the API.
 */
export function legacyCore(): boolean {
  return /^(1|true|yes|on)$/i.test(process.env.LEGACY_CORE_INTEGRATIONS ?? "");
}

/** The dock starts agent runs on Core, which the sign-in must have asked for. */
export function copilotDock(): boolean {
  return copilotUrl() !== null && env().OIDC_SCOPES.split(/\s+/).includes("core.agents:write");
}
