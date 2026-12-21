import { destination, filterKeys as keys } from "@/lib/application-filters";
import { Bookmark, BookmarkPlus, Trash2 } from "lucide-react";
import { getTranslations } from "next-intl/server";
import { ActionButton, ActionDetails, ActionForm, SubmitButton } from "@/components/action-form";
import { AppLink } from "@/components/app-link";
import { api } from "@/lib/api/client";
import { getMe } from "@/lib/session";
import { deleteView, saveView } from "./actions";

type View = {
  id: string;
  owner_id: string;
  name: string;
  filters: Record<string, unknown>;
};

export async function SavedViews({ filters }: { filters: Record<string, string | undefined> }) {
  const t = await getTranslations("applications");
  const me = await getMe();
  if (!me) return null;
  const result = await (await api()).GET("/v1/saved-views", { params: { query: { resource: "applications" } } });
  if (!result.data) return null;
  const views = result.data as unknown as View[];
  return (
    <div className="mb-5 flex flex-wrap items-center gap-2 text-sm">
      {views.map((view) => (
        <div key={view.id} className="inline-flex max-w-full items-center rounded-xl border border-line bg-surface">
          <AppLink
            href={destination(view)}
            className="flex min-w-0 items-center gap-2 px-3 py-2 hover:text-product max-sm:min-h-11"
          >
            <Bookmark className="size-4 shrink-0" aria-hidden />
            <span className="truncate">{view.name}</span>
          </AppLink>
          {me.id === view.owner_id && (
            <ActionButton
              size="sm"
              variant="ghost"
              className="max-sm:min-h-12 max-sm:min-w-12"
              action={deleteView}
              fields={{ view_id: view.id }}
              aria-label={t("deleteView", { name: view.name })}
            >
              <Trash2 className="size-4" aria-hidden />
            </ActionButton>
          )}
        </div>
      ))}
      <ActionDetails>
        <summary className="flex cursor-pointer items-center gap-2 rounded-xl px-3 py-2 text-product hover:bg-surface max-sm:min-h-11">
          <BookmarkPlus className="size-4" aria-hidden />
          {t("saveView")}
        </summary>
        <ActionForm reset action={saveView} className="my-2 flex flex-wrap gap-2">
          {keys.map((k) => (
            <input type="hidden" key={k} name={k} value={filters[k] ?? ""} />
          ))}
          <input
            name="name"
            maxLength={120}
            required
            placeholder={t("viewName")}
            aria-label={t("viewName")}
            className="min-w-0 rounded-lg border bg-surface px-3 py-2 max-sm:min-h-11"
          />
          <SubmitButton size="sm" className="max-sm:min-h-12 max-sm:min-w-12">
            {t("save")}
          </SubmitButton>
        </ActionForm>
      </ActionDetails>
    </div>
  );
}
