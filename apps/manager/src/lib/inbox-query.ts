export type InboxParams = Record<string, string | string[] | undefined>;
export const inboxStatuses = ["open", "overdue", "answered", "escalated", "closed"];

export function inboxQuery(input: InboxParams) {
  const params: Record<string, string> = {};
  const invalid = ["q", "status", "cursor", "branch_id"].some((key) => Array.isArray(input[key]));
  const q = typeof input.q === "string" ? input.q.trim() : "";
  const status = typeof input.status === "string" ? input.status : "";
  const branch = typeof input.branch_id === "string" ? input.branch_id : "";
  const cursor = typeof input.cursor === "string" ? input.cursor : "";
  if (q.length > 0 && q.length <= 80) params.q = q;
  if (inboxStatuses.includes(status)) params.status = status;
  if (/^[a-zA-Z0-9_-]{1,40}$/.test(branch)) params.branch_id = branch;
  if (/^[a-zA-Z0-9_-]{1,200}$/.test(cursor)) params.cursor = cursor;
  const invalidCursor = Boolean(cursor && !params.cursor);
  const invalidFilters =
    invalid ||
    q.length > 80 ||
    Boolean(branch && !params.branch_id) ||
    Boolean(status && status !== "all" && !params.status);
  const suffix = new URLSearchParams(params).toString();
  return {
    params,
    invalidCursor,
    invalidFilters,
    query: { ...params, status: params.status ?? "all", limit: 20 },
    href: (id?: string) => (id ? "/inbox/" + encodeURIComponent(id) : "/inbox") + (suffix ? "?" + suffix : ""),
  };
}
