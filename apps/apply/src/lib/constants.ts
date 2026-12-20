import { type BrandId, PRODUCTS } from "@resana/ui/brand";

/** The OTP challenge in flight (id and masked number), httpOnly, 10 minutes. */
export const OTP_COOKIE = "fori_otp";
/** The single-use proof that this person owns the number (otv_…), httpOnly, 30 minutes. */
export const PROOF_COOKIE = "fori_proof";
/** A verified device for documents and offers (per candidate), httpOnly, 30 days. */
export const DEVICE_COOKIE = "fori_device";

export const PRODUCT = "fori" as const;

const KNOWN: readonly string[] = PRODUCTS.map((p) => p.id);
export const BRAND_ID = (KNOWN.includes(PRODUCT) ? PRODUCT : "resana") as BrandId;
