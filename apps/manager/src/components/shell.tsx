"use client";

import { ReviewScope } from "@/components/panel-review";

import { CopilotDock, askCopilot } from "@resana/ui/ai";
import { AppShell, type NavSection } from "@resana/ui/app-shell";
import { Avatar } from "@resana/ui/avatar";
import { Button } from "@resana/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@resana/ui/dropdown-menu";
import { LocaleSwitcher } from "@resana/ui/locale-switcher";
import { ThemeToggle } from "@resana/ui/theme";
import {
  BarChart3,
  Bot,
  BookOpen,
  Building2,
  CalendarCheck,
  ClipboardList,
  FileSignature,
  Inbox,
  LayoutDashboard,
  LayoutGrid,
  ListChecks,
  Bell,
  LogOut,
  Puzzle,
  Plus,
  UserRoundSearch,
  Users,
} from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import type { ComponentProps, ReactNode } from "react";
import { CommandField, CommandPalette, CopilotStrip, copilotLabel, suggestionsFor } from "@/components/command-palette";
import { Link, usePathname, useRouter } from "@/i18n/navigation";
import { InstallNotice } from "./install-notice";

function ShellLink({ href, ...props }: Omit<ComponentProps<typeof Link>, "href"> & { href: string }) {
  return <Link href={href as ComponentProps<typeof Link>["href"]} {...props} />;
}

/** Console of HQ, region and branch managers; shift leads mostly live in «امروز». */
export function Shell({
  brand,
  userName,
  conversationKey = "",
  copilotUrl = null,
  noticesUrl = null,
  copilotApi = false,
  companion = false,
  installed = true,
  children,
}: {
  brand: ReactNode;
  userName: string;
  conversationKey?: string;
  /** Core's copilot on the Resana Hire Stack; the command menu then also asks Resana Copilot. */
  copilotUrl?: string | null;
  /** Core's page for what reaches this person outside the app. */
  noticesUrl?: string | null;
  /** Core takes agent runs from this console: the dock answers in place instead of opening Core's page. */
  copilotApi?: boolean;
  /** The old Core's browser companion is on: its settings page is in the menu. */
  companion?: boolean;
  installed?: boolean;
  children: ReactNode;
}) {
  const t = useTranslations("shell");
  const locale = useLocale();
  const pathname = usePathname();
  const router = useRouter();
  const nav: NavSection[] = [
    {
      items: [
        { href: "/dashboard", label: t("dashboard"), icon: <LayoutDashboard /> },
        { href: "/today", label: t("today"), icon: <CalendarCheck /> },
        { href: "/applications", label: t("applications"), icon: <Users /> },
        { href: "/offers", label: t("offers"), icon: <FileSignature /> },
        { href: "/replacements", label: t("replacements"), icon: <UserRoundSearch /> },
        { href: "/inbox", label: t("inbox"), icon: <Inbox /> },
        { href: "/tasks", label: t("tasks"), icon: <ListChecks /> },
        { href: "/agent-actions", label: t("agentActions"), icon: <Bot /> },
      ],
    },
    {
      title: t("hq"),
      items: [
        { href: "/requisitions", label: t("requisitions"), icon: <ClipboardList /> },
        { href: "/staffing", label: t("staffing"), icon: <LayoutGrid /> },
        { href: "/branches", label: t("branches"), icon: <Building2 /> },
        { href: "/reports", label: t("reports"), icon: <BarChart3 /> },
        ...(companion ? [{ href: "/companion", label: t("companion"), icon: <Puzzle /> }] : []),
      ],
    },
  ];
  const pages = nav.flatMap((section) => section.items.map((item) => ({ href: item.href, label: item.label })));
  return (
    <>
      <AppShell
        brand={brand}
        sidebarFooter={
          <Link href="/requisitions/new" className="new-role">
            <Plus className="size-4" />
            {locale === "fa" ? "درخواست نیروی جدید" : "New staffing request"}
          </Link>
        }
        nav={nav}
        pathname={pathname}
        linkComponent={ShellLink}
        navLabel={t("navigation")}
        topbarStart={
          <CommandField
            locale={locale}
            copilot={Boolean(copilotUrl)}
            {...(copilotApi ? { product: "fori", pathname } : {})}
          />
        }
        copilot={
          copilotUrl
            ? {
                href: copilotUrl,
                label: copilotLabel(locale),
                ...(copilotApi ? { onOpen: () => askCopilot() } : {}),
              }
            : undefined
        }
        banner={
          copilotUrl && copilotApi ? (
            <CopilotStrip url={copilotUrl} product="fori" locale={locale} pathname={pathname} inPlace={copilotApi} />
          ) : null
        }
        topbarEnd={
          <>
            <CommandField locale={locale} copilot={Boolean(copilotUrl)} compact />
            <LocaleSwitcher
              options={[
                { locale: "fa", href: pathname === "/" ? "/" : pathname },
                { locale: "en", href: `/en${pathname === "/" ? "" : pathname}` },
              ]}
            />
            <ThemeToggle />
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button variant="ghost" size="icon" aria-label={t("account")}>
                  <Avatar name={userName} size="sm" />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent>
                <DropdownMenuLabel>{userName}</DropdownMenuLabel>
                <DropdownMenuSeparator />
                <DropdownMenuItem asChild>
                  <Link href="/docs">
                    <BookOpen aria-hidden /> {locale === "fa" ? "راهنمای فوری" : "Fori guide"}
                  </Link>
                </DropdownMenuItem>
                {noticesUrl ? (
                  <DropdownMenuItem asChild>
                    <a href={noticesUrl} target="_blank" rel="noreferrer">
                      <Bell /> {t("noticeSettings")}
                    </a>
                  </DropdownMenuItem>
                ) : null}
                <form action="/api/auth/logout" method="post">
                  <DropdownMenuItem asChild>
                    <button type="submit" className="w-full">
                      <LogOut /> {t("signOut")}
                    </button>
                  </DropdownMenuItem>
                </form>
              </DropdownMenuContent>
            </DropdownMenu>
          </>
        }
      >
        <InstallNotice installed={installed} />
        <ReviewScope href={companion ? null : copilotUrl}>{children}</ReviewScope>
      </AppShell>
      <CommandPalette
        url={copilotUrl}
        product="fori"
        pathname={pathname}
        locale={locale}
        inPlace={copilotApi && Boolean(copilotUrl)}
        links={pages}
        onNavigate={(href) => router.push(href as Parameters<typeof router.push>[0])}
      />
      {copilotUrl && copilotApi ? (
        <CopilotDock
          product="fori"
          key={conversationKey}
          owner={conversationKey}
          productName={locale === "fa" ? "فوری" : "Fori"}
          locale={locale === "fa" ? "fa" : "en"}
          pathname={pathname}
          suggestions={suggestionsFor("fori", locale === "fa" ? "fa" : "en", pathname)}
          fullHref={copilotUrl}
        />
      ) : null}
    </>
  );
}
