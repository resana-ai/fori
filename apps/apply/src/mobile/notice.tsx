/** @jsxImportSource hono/jsx */
"use no memo";
import { Alert } from "@/mobile/parts";
import { getTranslations } from "next-intl/server";

/** The outcome of the last form (from `?notice=` or `?error=` after a server action redirect). */
export async function Notice({ notice, error }: { notice?: string; error?: string }) {
  const t = await getTranslations("notices");
  const e = await getTranslations("problems");
  if (error) {
    return (
      <Alert tone="danger" role="alert" className="mb-4">
        {e.has(error) ? e(error) : e("error")}
      </Alert>
    );
  }
  if (notice && t.has(notice)) {
    return (
      <Alert tone="success" role="status" className="mb-4">
        {t(notice)}
      </Alert>
    );
  }
  return null;
}

export { param } from "@/lib/query";
