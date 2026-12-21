import { ProductIcon } from "@resana/ui/product-icon";
import { getTranslations } from "next-intl/server";
import { BRAND_ID } from "@/lib/constants";

/** Product icon + name for the shell; a Server Component so the SVG art stays off the client bundle. */
export async function Brand({ org }: { org?: string | null }) {
  const t = await getTranslations("meta");
  return (
    <>
      <ProductIcon product={BRAND_ID} size={36} />
      <div className="hidden min-w-0 leading-tight min-[370px]:block">
        <p className="truncate text-sm font-bold sm:text-base">{t("name")}</p>
        {org ? <p className="hidden truncate text-xs text-muted sm:block">{org}</p> : null}
      </div>
    </>
  );
}
