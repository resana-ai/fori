"use client";

import { LocaleSwitcher } from "@resana/ui/locale-switcher";
import { usePathname } from "@/i18n/navigation";

/** LocaleSwitcher preserves the same page's filters and anchor, including booking status. */
export function Language() {
  const pathname = usePathname();
  const rest = pathname === "/" ? "" : pathname;
  return (
    <LocaleSwitcher
      options={[
        { locale: "fa", href: rest || "/" },
        { locale: "en", href: `/en${rest}` },
      ]}
    />
  );
}
