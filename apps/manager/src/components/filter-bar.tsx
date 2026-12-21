"use client";

import { Input } from "@resana/ui/input";
import { NativeSelect } from "@resana/ui/select";
import { Search } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { useTranslations } from "next-intl";
import { useEffect, useState, useTransition } from "react";
import { usePathname, useRouter } from "@/i18n/navigation";
import { useDebounced } from "./action-form";
import { type Found, type Hits, RecordPicker } from "./record-picker";

export interface FilterPick {
  name: string;
  label: string;
  placeholder: string;
  selected: Found | null;
  search: (words: string, cursor?: string) => Promise<Hits>;
}

export interface FilterSelect {
  name: string;
  label: string;
  options: { value: string; label: string }[];
}

/**
 * Search box + selects bound to the URL (`?q=…&status=…`), so filters survive reloads, can be
 * shared as links, and the server component re-renders the list. Changing a filter drops the cursor.
 */
export function FilterBar({
  search,
  picks = [],
  selects = [],
}: {
  search?: string;
  picks?: FilterPick[];
  selects?: FilterSelect[];
}) {
  const t = useTranslations("common");
  const params = useSearchParams();
  const pathname = usePathname();
  const router = useRouter();
  const [pending, start] = useTransition();
  const asked = params.get("q") ?? "";
  const [q, setQ] = useState(asked);
  const [seen, setSeen] = useState(asked);
  const debounced = useDebounced(q, 350);
  // the address changed by a link ("clear all", back): the box follows, typing is left alone
  if (seen !== asked) {
    setSeen(asked);
    if (asked !== debounced) setQ(asked);
  }

  const push = (changes: Record<string, string>) => {
    const next = new URLSearchParams(params.toString());
    for (const [key, value] of Object.entries(changes)) {
      if (value) next.set(key, value);
      else next.delete(key);
    }
    if (search !== undefined && !("q" in changes)) {
      if (q) next.set("q", q);
      else next.delete("q");
    }
    next.delete("cursor");
    const query = next.toString();
    start(() => router.replace(`${pathname}${query ? `?${query}` : ""}` as never, { scroll: false }));
  };

  useEffect(() => {
    if ((params.get("q") ?? "") !== debounced) push({ q: debounced });
    // only the debounced text drives this effect
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [debounced]);

  return (
    <div role="search" aria-busy={pending} className="mb-4 flex flex-wrap items-center gap-2">
      {search !== undefined ? (
        <div className="relative min-w-56 flex-1">
          <Search
            aria-hidden
            className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-muted"
          />
          <Input
            type="search"
            value={q}
            onChange={(event) => setQ(event.target.value)}
            placeholder={search}
            aria-label={search || t("search")}
            className="h-11 ps-9"
          />
        </div>
      ) : null}
      {picks.map((pick) => (
        <RecordPicker
          key={pick.name}
          label={pick.label}
          placeholder={pick.placeholder}
          selected={pick.selected}
          search={pick.search}
          onPick={(found) => push({ [pick.name]: found?.id ?? "" })}
          className="w-full sm:w-52"
        />
      ))}
      {selects.map((select) => (
        <div key={select.name} className="min-w-0 max-sm:flex-[1_1_11rem] sm:min-w-40">
          <NativeSelect
            aria-label={select.label}
            value={params.get(select.name) ?? ""}
            onChange={(event) => push({ [select.name]: event.target.value })}
            className="h-11 w-full"
          >
            <option value="">{select.label}</option>
            {select.options.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </NativeSelect>
        </div>
      ))}
    </div>
  );
}
