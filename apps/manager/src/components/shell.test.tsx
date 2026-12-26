import { fireEvent, render, screen, within } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { describe, expect, it, vi } from "vitest";
import messages from "@/i18n/messages/fa.json";
import { Shell } from "./shell";

const push = vi.fn();

vi.mock("@/i18n/navigation", () => ({
  Link: ({ href, children, ...props }: { href: string; children: React.ReactNode }) => (
    <a href={href} {...props}>
      {children}
    </a>
  ),
  usePathname: () => "/dashboard",
  useRouter: () => ({ push }),
}));

describe("Shell", () => {
  it("renders the product navigation in Persian with the current page marked", () => {
    render(
      <NextIntlClientProvider locale="fa" messages={messages}>
        <Shell brand={<span>برند</span>} userName="نگار احمدی">
          <p>محتوا</p>
        </Shell>
      </NextIntlClientProvider>,
    );
    const nav = screen.getAllByRole("navigation", { name: messages.shell.navigation })[0] as HTMLElement;
    expect(within(nav).getByRole("link", { name: messages.shell.dashboard })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("button", { name: messages.shell.account })).toBeInTheDocument();
    expect(screen.getByRole("main")).toHaveTextContent("محتوا");
  });

  it("puts the command field in the top bar and jumps to a page from the menu", () => {
    render(
      <NextIntlClientProvider locale="fa" messages={messages}>
        <Shell brand={<span>برند</span>} userName="نگار احمدی" copilotUrl="http://core.localhost:8080/copilot">
          <p>محتوا</p>
        </Shell>
      </NextIntlClientProvider>,
    );
    const [field] = screen.getAllByRole("button", { name: "از دستیار بپرسید یا نام صفحه را بنویسید…" });
    fireEvent.click(field as HTMLElement);
    const dialog = screen.getByRole("dialog", { name: "جست‌وجو و دستیار" });
    const pages = within(dialog).getByRole("group", { name: "برو به" });
    fireEvent.click(within(pages).getByRole("option", { name: new RegExp(messages.shell.requisitions) }));
    expect(push).toHaveBeenCalledWith("/requisitions");
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});
