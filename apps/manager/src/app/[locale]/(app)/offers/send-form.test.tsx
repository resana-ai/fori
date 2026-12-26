import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { renderUI } from "@/test/intl";
import { shiftAt, slotFilters, filterQuery } from "../today/slot-filters";
import { SendForm, type Draft } from "./send-form";

const send = vi.hoisted(() => vi.fn());
vi.mock("./actions", () => ({ sendOffers: send }));
vi.mock("@resana/ui/toast", () => ({ toast: vi.fn() }));

const draft = (id: string, change: Partial<Draft["review"]> = {}): Draft => ({
  id,
  name: "Sara " + id,
  phone: "0001",
  role: "Cashier",
  branch: "East",
  shift: "Early",
  pay: "15 million",
  start: "Tomorrow",
  review: {
    text: "پیام متقاضی",
    notice: "notice-1",
    channels: ["sms"],
    available: true,
    revision: "revision-" + id,
    response_hours: 24,
    ...change,
  },
});

beforeEach(() => {
  send.mockReset();
});

describe("offer consent review", () => {
  it("only sends selected, eligible revisions and disables opted out drafts", async () => {
    const user = userEvent.setup();
    send.mockResolvedValue({ ok: true });
    renderUI(
      <SendForm
        drafts={[
          draft("a"),
          draft("b"),
          draft("c", { channels: [] }),
          draft("d", { notice: null }),
          draft("e", { available: false }),
        ]}
      />,
      "en",
    );
    const choices = screen.getAllByRole("checkbox");
    expect(choices).toHaveLength(2);
    expect(screen.getByText("No consent on file")).toBeVisible();
    expect(screen.getByText("No permitted channel")).toBeVisible();
    expect(screen.getByRole("button")).toBeDisabled();
    await user.click(choices[1]!);
    await user.click(screen.getByRole("button"));
    await waitFor(() => expect(send).toHaveBeenCalledTimes(1));
    const body = send.mock.calls[0]![0] as FormData;
    expect(body.getAll("offer_ids")).toEqual(["b"]);
    expect(body.get("review:b")).toBe("revision-b");
    expect(body.get("expected_count")).toBe("1");
    expect(screen.getByRole("button")).toBeDisabled();
  });
  it("requires the whole agent batch before approval", async () => {
    const user = userEvent.setup();
    send.mockResolvedValue({ ok: true });
    renderUI(<SendForm drafts={[draft("one"), draft("two")]} requestId="aga_1" />, "en");
    const choices = screen.getAllByRole("checkbox");
    await user.click(choices[0]!);
    expect(screen.getByRole("button")).toBeDisabled();
    await user.click(choices[1]!);
    await user.click(screen.getByRole("button"));
    await waitFor(() => expect(send).toHaveBeenCalledTimes(1));
    const data = send.mock.calls[0]![0] as FormData;
    expect(data.get("action_id")).toBe("aga_1");
    expect(data.getAll("offer_ids")).toEqual(["one", "two"]);
  });
  it("keeps the same selection while awaiting a one-time code and resets it after edits", async () => {
    const user = userEvent.setup();
    send.mockResolvedValue({ ok: true, data: { challenge: "challenge-id" } });
    renderUI(<SendForm drafts={Array.from({ length: 21 }, (_, index) => draft(String(index)))} />, "en");
    for (const choice of screen.getAllByRole("checkbox")) await user.click(choice);
    await user.click(screen.getByRole("button", { name: "Verify batch" }));
    const input = await screen.findByRole("textbox");
    expect(input).toHaveAccessibleName("One-time code");
    expect(screen.getByRole("button", { name: "Send 21 offers" })).toBeEnabled();
    await user.click(screen.getAllByRole("checkbox")[0]!);
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(screen.getByRole("button", { name: "Send 20 offers" })).toBeEnabled();
  }, 15000);
});
describe("branch queue restoration", () => {
  it("uses Tehran noon and 18:00 boundaries even on a device in another zone", () => {
    expect(["08:29", "08:30", "14:29", "14:30", "20:30"].map((time) => shiftAt("2026-11-01T" + time + ":00Z"))).toEqual(
      ["morning", "afternoon", "afternoon", "evening", "morning"],
    );
  });
  it("restores a recognized queue without passing search names, links or unknown filters", () => {
    const query = new URLSearchParams(
      "shift=evening&branch=brn_east&kind=trial_shift&queue=call&name=Sara&returnTo=other",
    );
    expect(filterQuery(slotFilters(query))).toBe("?branch=brn_east&shift=evening&kind=trial_shift&queue=call");
    expect(filterQuery(slotFilters(new URLSearchParams("branch=../new&queue=unknown&shift=late")))).toBe("");
  });
});
