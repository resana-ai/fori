/** The draft identifier is a link handle. Its separate proof lives only in an HttpOnly cookie. */
const SESSION = /^aps_[A-Za-z0-9_-]{1,36}$/;
const TRACKING = /^[A-Za-z0-9_-]{1,12}$/;
export const DRAFT_COOKIE = "fori_draft";

export function isSession(value?: string): value is string {
  return !!value && SESSION.test(value);
}

export function applicationPath(slug: string, tracking?: string, source?: string, session?: string) {
  const params = new URLSearchParams();
  if (tracking && TRACKING.test(tracking) && !tracking.startsWith("otv_")) params.set("t", tracking);
  if (source === "phone_call" || (source === "walk_in" && isSession(session))) params.set("src", source);
  if (isSession(session)) params.set("session", session);
  return "/j/" + encodeURIComponent(slug) + "/apply" + (params.size ? "?" + params : "");
}

/** Accept only canonical form destinations, so a stale tab cannot switch the application. */
export function applicationTarget(back: string) {
  const match = /^\/j\/([^/?#]+)\/apply(?:\?(.*))?$/.exec(back);
  if (!match?.[1]) return;
  let slug: string;
  try {
    slug = decodeURIComponent(match[1]);
  } catch {
    return;
  }
  if (/[\\/?#]/.test(slug) || slug === "." || slug === "..") return;
  const params = new URLSearchParams(match[2]);
  const tracking = params.get("t") ?? undefined;
  const source = params.get("src") ?? undefined;
  const id = params.get("session") ?? undefined;
  if (back !== applicationPath(slug, tracking, source, id)) return;
  return {
    slug,
    tracking,
    source,
    id,
    landing: applicationPath(slug, tracking, source),
  };
}

type Pending = {
  id?: string;
  to?: string;
  purpose?: string;
  back?: string;
  continueSms?: boolean;
};
export function pendingCode(value?: string): Pending {
  try {
    const result = JSON.parse(value ?? "{}");
    if (typeof result?.id === "string") return result;
  } catch {
    /* Expired or unreadable cookie. */
  }
  return {};
}

export function proofFor(value: string | undefined, id?: string): string | undefined {
  if (!isSession(id) || !value) return;
  try {
    const proof = JSON.parse(value);
    if (proof?.id === id && typeof proof.proof === "string" && /^otv_[a-zA-Z0-9_-]{1,36}$/.test(proof.proof))
      return proof.proof;
  } catch {
    /* Old, unscoped proof cookies require fresh verification. */
  }
}

export function draftSession(value: string | undefined, landing: string): string | undefined {
  if (!value) return;
  try {
    const draft = JSON.parse(value);
    if (draft?.landing === landing && isSession(draft.id)) return draft.id;
  } catch {
    /* Ignore expired or unreadable handles. */
  }
}
