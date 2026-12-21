const tehranHour = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Tehran", hour: "2-digit", hourCycle: "h23" });
export function shiftAt(iso: string) {
  const hour = Number(tehranHour.format(new Date(iso)));
  return hour < 12 ? "morning" : hour < 18 ? "afternoon" : "evening";
}

export function slotFilters(query: { get: (key: string) => string | null }) {
  const pick = <T extends string>(key: string, options: readonly T[]): T | "" => {
    const value = query.get(key);
    return options.find((option) => option === value) ?? "";
  };
  const branch = query.get("branch") ?? "";
  return {
    branch: /^[\w-]{1,40}$/.test(branch) ? branch : "",
    shift: pick("shift", ["morning", "afternoon", "evening"]),
    kind: pick("kind", ["group_interview", "trial_shift"]),
    queue: pick("queue", ["call", "confirmed", "attended", "free"]),
  };
}

export function filterQuery(filters: ReturnType<typeof slotFilters>) {
  const params = new URLSearchParams();
  for (const [name, value] of Object.entries(filters)) if (value) params.set(name, value);
  const text = params.toString();
  return text ? "?" + text : "";
}
