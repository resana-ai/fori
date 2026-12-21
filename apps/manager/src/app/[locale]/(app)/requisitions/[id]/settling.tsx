"use client";

import { useEffect } from "react";
import { useRouter } from "@/i18n/navigation";

/** While a board ad is being posted or closed, read the page again every few seconds. */
export function Settling({ every = 4000 }: { every?: number }) {
  const router = useRouter();
  useEffect(() => {
    const timer = setInterval(() => router.refresh(), every);
    return () => clearInterval(timer);
  }, [router, every]);
  return null;
}
