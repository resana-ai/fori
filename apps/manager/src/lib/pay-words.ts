import { getTranslations } from "next-intl/server";
import type { PayWords } from "./pay";

/** The words of a pay line in the request's language, for server components. */
export async function payWords(): Promise<PayWords> {
  // the keys are built from the pay's period, so the translator is used by plain string here
  const t = (await getTranslations("payLine")) as unknown as PayWords;
  return (key, values) => t(key, values);
}
