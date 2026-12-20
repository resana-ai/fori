/** RFC 9457 problem body returned by the API on errors. */
export interface Problem {
  type: string;
  title: string;
  status: number;
  detail?: string | null;
  code: string;
  [extra: string]: unknown;
}

export function isProblem(value: unknown): value is Problem {
  return typeof value === "object" && value !== null && "type" in value && "status" in value;
}

/** The problem's code ("slot_full"…), or "error" for anything unexpected. */
export function problemCode(error: unknown): string {
  return isProblem(error) && typeof error.code === "string" ? error.code : "error";
}
