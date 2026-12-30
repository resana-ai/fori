import { fireEvent, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import { MESSAGES, renderUI, translator } from "@/test/intl";
import { createRequisition } from "./actions";
import { RequisitionForm } from "./requisition-form";

let lang: "en" | "fa" = "fa";
const push = vi.fn();
const submit = vi.fn();
vi.mock("server-only", () => ({}));
vi.mock("next-intl/server", () => ({ getTranslations: async (ns: string) => translator(ns, lang) }));
vi.mock("next/cache", () => ({ refresh: vi.fn() }));
vi.mock("next/navigation", () => ({ redirect: vi.fn() }));
vi.mock("@/i18n/navigation", () => ({ useRouter: () => ({ push }) }));
vi.mock("@/lib/api/client", () => ({ api: async () => ({ POST: submit }) }));
vi.mock("@/lib/pickers", () => ({ findActiveBranches: vi.fn() }));
vi.mock("@resana/ui/toast", () => ({ toast: vi.fn() }));

beforeEach(() => {
  push.mockReset();
  submit.mockReset().mockResolvedValue({ data: { id: "req_saved" }, response: { status: 201, ok: true } });
});

it.each([
  ["۰", "", 0, null],
  ["۰", "٠", 0, 0],
  ["۱۵٬۰۰۰٬۰۰۰", "18,000,000", 150_000_000, 180_000_000],
  ["١٥ ٠٠٠ ٠٠٠", "  ", 150_000_000, null],
] as const)("keeps the entered range %s to %s in whole rials", async (low, high, min, max) => {
  const data = new FormData();
  data.set("pay_min", low);
  data.set("pay_max", high);
  await createRequisition(data);
  expect(submit.mock.calls[0]?.[1].body.pay).toMatchObject({ min, max });
});

it.each(["", "۱۵.۵", "1e6", "25,00", "۲۵ میلیون", "۹۹۹۹۹۹۹۹۹۹۹۹۹۹۹۹", "٬"])(
  "does not replace an unreadable minimum %s with a different amount",
  async (value) => {
    const data = new FormData();
    data.set("pay_min", value);
    const result = await createRequisition(data);
    expect(submit).not.toHaveBeenCalled();
    expect(result).toMatchObject({ ok: false, error: { fields: { pay_min: expect.any(String) } } });
  },
);

it.each(["fa", "en"] as const)("keeps the draft and focuses each invalid amount in %s", async (locale) => {
  lang = locale;
  const words = MESSAGES[lang].requisitions.form;
  const { container } = renderUI(<RequisitionForm branches={[{ id: "br_1", name: "Gate" }]} channels={[]} />, lang);
  const user = userEvent.setup();
  const field = (name: string) => container.querySelector<HTMLInputElement>(`input[name="${name}"]`)!;
  const minimum = field("pay_min");
  const maximum = field("pay_max");
  const submitButton = screen.getByRole("button", { name: words.submit });
  await user.type(field("title"), "Store lead");
  const branch = screen.getByRole("checkbox", { name: "Gate" });
  await user.click(branch);
  fireEvent.change(minimum, { target: { value: "ده میلیون" } });
  await user.click(submitButton);
  await waitFor(() => expect(minimum).toHaveFocus());
  expect(minimum).toHaveValue("ده میلیون");
  expect(minimum).toHaveAccessibleDescription(words.payNumber);
  expect(minimum).toHaveAttribute("aria-invalid", "true");
  fireEvent.change(minimum, { target: { value: "۱۵٬۰۰۰٬۰۰۰" } });
  fireEvent.change(maximum, { target: { value: "18m" } });
  await user.click(submitButton);
  await waitFor(() => expect(maximum).toHaveFocus());
  expect(maximum).toHaveAccessibleDescription(words.payNumber);
  expect(minimum).toHaveValue("۱۵٬۰۰۰٬۰۰۰");
  expect(field("title")).toHaveValue("Store lead");
  expect(branch).toBeChecked();
  expect(submit).not.toHaveBeenCalled();
  await user.clear(maximum);
  await user.click(submitButton);
  await waitFor(() => expect(push).toHaveBeenCalledWith("/requisitions/req_saved"));
  expect(submit).toHaveBeenCalledTimes(1);
  expect(submit.mock.calls[0]?.[1].body.pay).toMatchObject({ min: 150_000_000, max: null });
});
