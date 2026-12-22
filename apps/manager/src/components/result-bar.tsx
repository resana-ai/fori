import { AppLink } from "./app-link";

type Params = Record<string, string | string[] | undefined>;

/** How many rows the filters leave in all, and one way out of every filter at once. */
export function ResultBar({
  path,
  params,
  total,
  fa,
}: {
  path: string;
  params: Params;
  total?: number | null;
  fa: boolean;
}) {
  const filtered = Object.entries(params).some(([key, value]) => key !== "cursor" && value?.length);
  if (total == null && !filtered) return null;
  const count = (total ?? 0).toLocaleString(fa ? "fa-IR" : "en");
  return (
    <div className="mb-4 flex flex-wrap items-center justify-between gap-3 text-sm">
      <p role="status" className="tabular-nums text-muted">
        {total == null ? null : fa ? `${count} نتیجه` : `${count} ${total === 1 ? "result" : "results"}`}
        {total === 0 && filtered ? (
          <span className="ms-2">
            {fa ? "واژه‌های کم‌تری بنویسید یا یک فیلتر را بردارید." : "Use fewer words or remove a filter."}
          </span>
        ) : null}
      </p>
      {filtered ? (
        <AppLink href={path} className="inline-flex items-center underline underline-offset-4 max-sm:min-h-11">
          {fa ? "پاک کردن همهٔ فیلترها" : "Clear all filters"}
        </AppLink>
      ) : null}
    </div>
  );
}
