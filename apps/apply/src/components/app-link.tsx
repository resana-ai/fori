import type { ComponentProps } from "react";
import { useLocale } from "next-intl";
import { Link } from "@/i18n/navigation";

type Href = ComponentProps<typeof Link>["href"];

/** Use document navigation for the lost-link form. It returns an HTML
 * response, so prefetching it as a React Server Component is inappropriate. */
export function AppLink({ href, ...props }: Omit<ComponentProps<"a">, "href"> & { href: string }) {
  const locale = useLocale();
  if (href === "/" || href.startsWith("/#")) {
    const home = locale === "en" ? "/en" : "/";
    return <a href={home + href.slice(1)} {...props} />;
  }
  return <Link href={href as Href} {...props} />;
}
