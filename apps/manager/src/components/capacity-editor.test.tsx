import { fireEvent, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { components } from "@/lib/api/schema";
import { saveCapacity } from "@/lib/capacity-actions";
import { MESSAGES, renderUI } from "@/test/intl";
import { CapacityEditor } from "./capacity-editor";

vi.mock("@/lib/capacity-actions", () => ({ saveCapacity: vi.fn() }));
const save = vi.mocked(saveCapacity);
const slot: components["schemas"]["CapacityTemplateOut"] = {
  id: "cap_1",
  kind: "group_interview",
  start: "09:45",
  weekdays: [2, 3],
  duration_min: 30,
  capacity: 2,
  active: true,
  host_user_ids: ["u_one"],
  overbook_cap: 1.2,
  trial_pay: null,
  includes_night_hours: false,
};
const plan = { editable: true, items: [slot], slots_created: 0, slots_removed: 0 };
const click = (name: string) => fireEvent.click(screen.getByRole("button", { name }));
const words = MESSAGES.en.branches.plan;
function show(editable = true) {
  return renderUI(<CapacityEditor branch="brn_a" version={7} plan={{ ...plan, editable }} />, "en");
}
describe("Branch appointment plan", () => {
  beforeEach(() => save.mockReset());
  it("hides all mutations when the branch or token is read-only", () => {
    show(false);
    expect(screen.getByText("09:45")).toBeVisible();
    expect(screen.queryByRole("button")).toBeNull();
  });
  it("requires an explicit confirmation and preserves hosts, overbooking and minutes", async () => {
    save.mockResolvedValue({ ok: true, data: { created: 4, retired: 3 } });
    show();
    click(words.edit);
    fireEvent.change(screen.getByLabelText(words.seats), { target: { value: "۶" } });
    click(words.review);
    expect(save).not.toHaveBeenCalled();
    click(words.back);
    expect(screen.getByLabelText(words.seats)).toHaveValue("۶");
    click(words.review);
    click(words.save);
    await waitFor(() =>
      expect(save).toHaveBeenCalledWith("brn_a", 7, [
        {
          kind: "group_interview",
          start: "09:45",
          weekdays: [2, 3],
          duration_min: 30,
          capacity: 6,
          active: true,
          host_user_ids: ["u_one"],
          overbook_cap: 1.2,
          trial_pay: null,
        },
      ]),
    );
    expect(await screen.findByRole("status")).toHaveTextContent("4");
  });
  it("checks the schedule before staging a trial and converts Persian digits without changing the rial amount", async () => {
    save.mockResolvedValue({ ok: true });
    renderUI(<CapacityEditor branch="brn_b" version={4} plan={{ ...plan, items: [] }} />);
    const t = MESSAGES.fa.branches.plan;
    click(t.add);
    click(t.review);
    expect(screen.getByRole("alert")).toHaveTextContent(t.missingDays);
    fireEvent.click(screen.getByLabelText(t.days0));
    fireEvent.change(screen.getByLabelText(MESSAGES.fa.branches.kind), { target: { value: "trial_shift" } });
    fireEvent.change(screen.getByLabelText(t.pay), { target: { value: "۲٬۳۰۰٬۵۰۰" } });
    click(t.review);
    expect(save).not.toHaveBeenCalled();
    click(t.save);
    await waitFor(() =>
      expect(save).toHaveBeenCalledWith("brn_b", 4, [
        expect.objectContaining({ trial_pay: 2300500, weekdays: [0], kind: "trial_shift" }),
      ]),
    );
  });
  it("rejects duplicate starts across kinds and preserves the saved plan", () => {
    renderUI(
      <CapacityEditor branch="brn_b" version={7} plan={{ ...plan, items: [{ ...slot, start: "09:00" }] }} />,
      "en",
    );
    click(words.add);
    fireEvent.click(screen.getByLabelText(words.days2));
    click(words.review);
    expect(screen.getByRole("alert")).toHaveTextContent(words.duplicate);
    expect(save).not.toHaveBeenCalled();
  });
  it.each(["en", "fa"] as const)("never treats misplaced separators as new trial pay or seats in %s", (locale) => {
    const t = MESSAGES[locale].branches.plan;
    renderUI(
      <CapacityEditor
        branch="brn_a"
        version={7}
        plan={{ ...plan, items: [{ ...slot, kind: "trial_shift", trial_pay: 240000 }] }}
      />,
      locale,
    );
    click(t.edit);
    const seats = screen.getByLabelText(t.seats);
    const pay = screen.getByLabelText(t.pay);
    fireEvent.change(seats, { target: { value: "۲ ۵" } });
    click(t.review);
    expect(screen.getByRole("alert")).toHaveTextContent(t.invalidSeats);
    fireEvent.change(seats, { target: { value: "۲۵" } });
    fireEvent.change(pay, { target: { value: "٢٤٬٠٠" } });
    click(t.review);
    expect(screen.getByRole("alert")).toHaveTextContent(t.invalidPay);
    expect(pay).toHaveValue("٢٤٬٠٠");
    expect(save).not.toHaveBeenCalled();
    fireEvent.change(pay, { target: { value: "٢٤٠٬٠٠٠" } });
    click(t.review);
    expect(screen.getByRole("button", { name: t.save })).toBeVisible();
    expect(save).not.toHaveBeenCalled();
  });
  it("can cancel removal and cannot repeat a stale deletion", async () => {
    save.mockResolvedValue({ ok: false, error: { status: 412, title: "precondition failed" } });
    show();
    click(words.remove);
    click(words.cancel);
    expect(screen.getByRole("button", { name: words.remove })).toHaveFocus();
    expect(save).not.toHaveBeenCalled();
    click(words.remove);
    click(words.removeConfirm);
    expect(await screen.findByRole("alert")).toHaveTextContent(words.stale);
    expect(screen.queryByRole("button", { name: words.removeConfirm })).toBeNull();
    expect(screen.getByRole("button", { name: words.reload })).toBeVisible();
    expect(save).toHaveBeenCalledWith("brn_a", 7, []);
    expect(save).toHaveBeenCalledTimes(1);
  });
});
