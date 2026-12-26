import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { CommandField, CommandPalette, CopilotStrip, suggestionsFor } from "@/components/command-palette";

const LINKS = [
  { href: "/dashboard", label: "Today" },
  { href: "/new-hires", label: "New hires" },
  { href: "/reports", label: "Reports" },
];
const CORE = "https://core.example/copilot?org=org_06H5K1P585V259SWNFDK6AWE3R";

describe("CommandPalette", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("opens with Ctrl+K and jumps to the page the person typed", () => {
    const go = vi.fn();
    render(<CommandPalette product="fori" locale="en" links={LINKS} onNavigate={go} />);
    expect(screen.queryByRole("dialog")).toBeNull();
    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    const dialog = screen.getByRole("dialog");
    const input = within(dialog).getByRole("combobox");
    expect(within(dialog).getAllByRole("option")).toHaveLength(3);
    fireEvent.change(input, { target: { value: "rep" } });
    expect(within(dialog).getAllByRole("option")).toHaveLength(1);
    fireEvent.keyDown(input, { key: "Enter" });
    expect(go).toHaveBeenCalledWith("/reports");
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("only offers pages outside the Resana Hire Stack", () => {
    render(<CommandPalette product="fori" locale="en" links={LINKS} />);
    fireEvent.keyDown(window, { key: "k", metaKey: true });
    const kinds = screen.getAllByRole("option").map((option) => option.getAttribute("data-kind"));
    expect(new Set(kinds)).toEqual(new Set(["link"]));
    fireEvent.change(screen.getByRole("combobox"), { target: { value: "zzz" } });
    expect(screen.queryAllByRole("option")).toHaveLength(0);
    expect(screen.getByText("Nothing matches. Try another word.")).toBeInTheDocument();
  });

  it("starts with the AI review for this workspace", () => {
    const open = vi.spyOn(window, "open").mockImplementation(() => null);
    render(<CommandPalette url={CORE} product="fori" locale="en" links={LINKS} />);
    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    fireEvent.click(screen.getAllByRole("option")[0]!);
    expect(open).toHaveBeenCalledWith(
      CORE + "&lang=en&playbook=pipeline_insights&days=30",
      "_blank",
      "noopener,noreferrer",
    );
  });

  it("never forwards an arbitrary search to the Copilot URL", () => {
    const open = vi.spyOn(window, "open").mockImplementation(() => null);
    render(<CommandPalette url={CORE} product="fori" locale="en" links={LINKS} />);
    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    const input = screen.getByRole("combobox");
    fireEvent.change(input, { target: { value: "private@example.org" } });
    expect(screen.queryAllByRole("option")).toHaveLength(0);
    fireEvent.keyDown(input, { key: "Enter" });
    expect(open).not.toHaveBeenCalled();
    fireEvent.change(input, { target: { value: "market" } });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(open).toHaveBeenCalledWith(CORE + "&lang=en&playbook=market_comparison", "_blank", "noopener,noreferrer");
  });

  it("closes on Escape and gives the focus back", () => {
    render(
      <>
        <CommandField locale="en" copilot={false} />
        <CommandPalette product="fori" locale="en" links={LINKS} />
      </>,
    );
    const field = screen.getByRole("button", { name: "Jump to a page…" });
    field.focus();
    fireEvent.click(field);
    expect(screen.getByRole("combobox")).toHaveFocus();
    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(field).toHaveFocus();
  });

  it("speaks Persian and lays the menu out right to left", () => {
    render(<CommandPalette url={CORE} product="fori" locale="fa" links={[{ href: "/reports", label: "گزارش‌ها" }]} />);
    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    const dialog = screen.getByRole("dialog", { name: "جست‌وجو و دستیار" });
    expect(dialog).toHaveAttribute("dir", "rtl");
    expect(within(dialog).getByRole("group", { name: "از دستیار رسانا بپرسید" })).toBeInTheDocument();
    expect(within(dialog).getByRole("group", { name: "برو به" })).toBeInTheDocument();
  });

  it("does not offer cross-workspace actions without an organization", () => {
    render(<CommandPalette url="https://core.example/copilot" product="fori" locale="en" links={[]} />);
    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    expect(screen.queryAllByRole("option")).toHaveLength(0);
  });
  it("offers questions about the page the person is on", () => {
    expect(suggestionsFor("fori", "en", "/staffing")[0]).toBe("Which branches are short of staff this week?");
    expect(suggestionsFor("fori", "en", "/settings")).toHaveLength(3);
    expect(suggestionsFor("fori", "fa", "/staffing")).toHaveLength(3);
    render(<CommandPalette url={CORE} product="fori" locale="en" links={[]} pathname="/staffing" inPlace />);
    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    expect(within(screen.getByRole("dialog")).getAllByRole("option")[0]).toHaveTextContent(
      "Which branches are short of staff this week?",
    );
  });

  it("puts Copilot's questions for the page one click away in the strip", () => {
    render(<CopilotStrip url={CORE} product="fori" locale="en" pathname="/staffing" />);
    const links = within(screen.getByRole("navigation", { name: "Copilot suggests" })).getAllByRole("link");
    expect(links).toHaveLength(3);
    expect(links[0]).toHaveAttribute("href", CORE + "&lang=en&playbook=pipeline_insights&days=30");
  });

  it("asks in place when the Copilot dock is on the page", () => {
    const asked = vi.fn();
    const opened = vi.spyOn(window, "open").mockImplementation(() => null);
    const onAsk = (event: Event) => asked((event as CustomEvent).detail);
    window.addEventListener("resana:copilot-ask", onAsk);
    render(<CommandPalette url={CORE} product="fori" locale="en" links={[]} pathname="/staffing" inPlace />);
    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    fireEvent.keyDown(within(screen.getByRole("dialog")).getByRole("combobox"), { key: "Enter" });
    expect(asked).toHaveBeenCalledWith({ goal: suggestionsFor("fori", "en", "/staffing")[0] });
    expect(opened).not.toHaveBeenCalled();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    window.removeEventListener("resana:copilot-ask", onAsk);
    opened.mockRestore();
  });

  it("briefs the page and asks from the strip without leaving it", () => {
    const asked = vi.fn();
    const onAsk = (event: Event) => asked((event as CustomEvent).detail);
    window.addEventListener("resana:copilot-ask", onAsk);
    render(<CopilotStrip url={CORE} product="fori" locale="en" pathname="/staffing" inPlace />);
    const strip = screen.getByRole("navigation", { name: "Copilot suggests" });
    expect(within(strip).queryByRole("link")).not.toBeInTheDocument();
    const chips = within(strip).getAllByRole("button");
    expect(chips[0]).toHaveTextContent("Brief me on this page");
    fireEvent.click(chips[0]!);
    fireEvent.click(within(strip).getByRole("button", { name: "Suggestions" }));
    fireEvent.click(within(strip).getByRole("button", { name: suggestionsFor("fori", "en", "/staffing")[0]! }));
    expect(asked.mock.calls).toEqual([[{ brief: true }], [{ goal: suggestionsFor("fori", "en", "/staffing")[0] }]]);
    window.removeEventListener("resana:copilot-ask", onAsk);
  });

  it.each(["fa", "en"] as const)("opens suggestions without asking and Escape restores focus in %s", (locale) => {
    const asked = vi.fn();
    window.addEventListener("resana:copilot-ask", asked);
    try {
      render(<CopilotStrip url={CORE} product="fori" locale={locale} pathname="/staffing" inPlace />);
      const toggle = screen.getByRole("button", { name: locale === "fa" ? "پیشنهادها" : "Suggestions" });
      const list = document.getElementById(toggle.getAttribute("aria-controls")!);
      expect(list).toHaveAttribute("data-expanded", "false");
      fireEvent.click(toggle);
      expect(toggle).toHaveAttribute("aria-expanded", "true");
      const last = within(list!).getAllByRole("button").at(-1)!;
      last.focus();
      fireEvent.keyDown(last, { key: "Escape" });
      expect(toggle).toHaveFocus();
      expect(toggle).toHaveAttribute("aria-expanded", "false");
      expect(list).toHaveAttribute("data-expanded", "false");
      expect(asked).not.toHaveBeenCalled();
    } finally {
      window.removeEventListener("resana:copilot-ask", asked);
    }
  });

  it("leads the top-bar field with Ask Copilot and a question for the page", () => {
    render(<CommandField locale="en" copilot product="fori" pathname="/staffing" />);
    expect(screen.getByRole("button", { name: /Ask Copilot/ })).toHaveTextContent(
      "Which branches are short of staff this week?",
    );
  });
});
