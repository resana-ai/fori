import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { MESSAGES, renderUI } from "@/test/intl";
import { searchKadrJobs, transferToKadr } from "./actions";
import { KadrPicker } from "./kadr-picker";

vi.mock("./actions", () => ({ searchKadrJobs: vi.fn(), transferToKadr: vi.fn() }));
const find = vi.mocked(searchKadrJobs);
const send = vi.mocked(transferToKadr);

const first = {
  items: [{ id: "job_1", title: "Engineer", city: "Tehran", status: "open" as const }],
  next_cursor: "opaque:+/=",
};
const last = { items: [{ id: "job_2", title: "Engineer", city: "Shiraz", status: "paused" as const }] };

beforeEach(() => {
  vi.resetAllMocks();
});

for (const lang of ["fa", "en"] as const) {
  const t = MESSAGES[lang].applications;
  const submit = () => screen.getByRole("button", { name: t.kadrSend });
  const pick = () => screen.getByRole("combobox", { name: t.kadrJob });
  const search = () => screen.getByRole("searchbox", { name: t.kadrSearchLabel });
  const click = (name: string) => fireEvent.click(screen.getByRole("button", { name }));

  it("clears the destination on each query and page, then asks before sharing in " + lang, async () => {
    find
      .mockResolvedValueOnce({ ok: true, data: last })
      .mockResolvedValueOnce({ ok: true, data: first })
      .mockResolvedValueOnce({ ok: true, data: first })
      .mockResolvedValueOnce({ ok: true, data: last });
    send.mockResolvedValue({ ok: true });
    renderUI(<KadrPicker id="app_1" initial={first} />, lang);
    expect(submit()).toBeDisabled();
    fireEvent.change(pick(), { target: { value: "job_1" } });
    expect(submit()).toBeEnabled();
    click(t.kadrNext);
    await screen.findByRole("option", { name: new RegExp(t.kadrPaused) });
    expect(find).toHaveBeenLastCalledWith("app_1", "", "opaque:+/=");
    expect(pick()).toHaveValue("");
    click(t.kadrPrevious);
    await screen.findByRole("option", { name: /Tehran/ });
    expect(find).toHaveBeenLastCalledWith("app_1", "", null);
    fireEvent.change(pick(), { target: { value: "job_1" } });
    fireEvent.change(search(), { target: { value: " مهندس " } });
    expect(screen.queryByRole("combobox")).toBeNull();
    click(t.kadrSearch);
    await screen.findByRole("option", { name: /Tehran/ });
    expect(find).toHaveBeenLastCalledWith("app_1", "مهندس", null);
    expect(submit()).toBeDisabled();
    click(t.kadrNext);
    await screen.findByRole("option", { name: /Shiraz/ });
    expect(find).toHaveBeenLastCalledWith("app_1", "مهندس", "opaque:+/=");
    fireEvent.change(pick(), { target: { value: "job_2" } });
    fireEvent.click(submit());
    const modal = await screen.findByRole("alertdialog");
    expect(modal).toHaveTextContent("Shiraz");
    expect(modal).toHaveTextContent(t.kadrConsent);
    expect(send).not.toHaveBeenCalled();
    fireEvent.click(within(modal).getByRole("button", { name: MESSAGES[lang].common.cancel }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    fireEvent.click(submit());
    const dialog = await screen.findByRole("alertdialog");
    fireEvent.click(within(dialog).getByRole("button", { name: t.kadrSend }));
    await waitFor(() => expect(send).toHaveBeenCalledTimes(1));
    expect(send.mock.calls[0]?.[0].get("job_id")).toBe("job_2");
    expect(send.mock.calls[0]?.[0].get("application_id")).toBe("app_1");
  });

  it("blocks stale destinations on consent loss and recovers from an empty search in " + lang, async () => {
    find
      .mockResolvedValueOnce({ ok: false, error: { status: 403, title: t.kadrUnavailable } })
      .mockResolvedValueOnce({ ok: true, data: first })
      .mockResolvedValueOnce({ ok: true, data: { items: [] } });
    renderUI(<KadrPicker id="app_1" initial={first} />, lang);
    fireEvent.change(pick(), { target: { value: "job_1" } });
    click(t.kadrNext);
    await screen.findByText(t.kadrUnavailable);
    expect(screen.queryByRole("combobox")).toBeNull();
    click(t.kadrReset);
    await screen.findByRole("option", { name: /Tehran/ });
    expect(find).toHaveBeenLastCalledWith("app_1", "", null);
    expect(submit()).toBeDisabled();
    fireEvent.change(search(), { target: { value: "unknown" } });
    click(t.kadrSearch);
    await screen.findByText(t.kadrNone);
    expect(send).not.toHaveBeenCalled();
  });
}
