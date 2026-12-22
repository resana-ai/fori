export const filterKeys = ["q", "status", "branch_id", "requisition_id", "sort"] as const;

export function destination(view: { filters: Record<string, unknown> }) {
  const url = new URLSearchParams();
  for (const key of filterKeys) {
    const value = view.filters[key];
    if (typeof value === "string" && value) url.set(key, value);
  }
  return "/applications?" + url.toString();
}

/** What an address chose; without its name when this person may not open it. */
export function chosen<T extends { id: string; label: string }>(
  id: string | undefined,
  found: T | null,
  fallback: string,
): T | { id: string; label: string } | null {
  return id ? (found ?? { id, label: fallback }) : null;
}
