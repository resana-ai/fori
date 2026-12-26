import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { renderUI } from "@/test/intl";

const toast = vi.fn();
const replace = vi.fn();
const push = vi.fn();
let search = new URLSearchParams();

vi.mock("@resana/ui/toast", () => ({ toast: (input: unknown) => toast(input), Toaster: () => null }));
vi.mock("next/navigation", () => ({ useSearchParams: () => search }));
vi.mock("@/i18n/navigation", () => ({
  Link: ({ href, children, ...props }: { href: string; children: React.ReactNode }) => (
    <a href={href} {...props}>
      {children}
    </a>
  ),
  usePathname: () => "/applications",
  useRouter: () => ({ replace, push }),
}));
const createRequisition = vi.fn();
vi.mock("@/lib/pickers", () => ({ findActiveBranches: vi.fn(async () => ({ items: [], total: 0 })) }));
vi.mock("@/app/[locale]/(app)/requisitions/actions", () => ({
  createRequisition: (...a: unknown[]) => createRequisition(...a),
}));

const { ActionButton, ActionForm, SubmitButton, useDebounced } = await import("./action-form");
const { FilterBar } = await import("./filter-bar");
const { RequisitionForm } = await import("@/app/[locale]/(app)/requisitions/requisition-form");

beforeEach(() => {
  toast.mockReset();
  replace.mockReset();
  push.mockReset();
  createRequisition.mockReset();
  search = new URLSearchParams();
  Element.prototype.hasPointerCapture ??= () => false;
  Element.prototype.scrollIntoView ??= () => {};
});
afterEach(() => vi.useRealTimers());

describe("ActionForm and ActionButton", () => {
  it("submits once with a stable idempotency key, toasts and resets", async () => {
    const seen: FormData[] = [];
    const action = vi.fn(async (data: FormData) => {
      seen.push(data);
      return { ok: true as const, message: "ثبت شد" };
    });
    const onSuccess = vi.fn();
    renderUI(
      <ActionForm action={action} onSuccess={onSuccess} reset aria-label="فرم">
        <label>
          عنوان <input name="title" />
        </label>
        <SubmitButton>ارسال</SubmitButton>
      </ActionForm>,
    );
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("عنوان"), "انباردار");
    await user.click(screen.getByRole("button", { name: "ارسال" }));
    await waitFor(() => expect(onSuccess).toHaveBeenCalled());
    expect(seen[0]?.get("title")).toBe("انباردار");
    expect(String(seen[0]?.get("_idem"))).toMatch(/^[0-9a-f-]{36}$/);
    expect(toast).toHaveBeenCalledWith({ title: "ثبت شد", tone: "success" });
    expect(screen.getByLabelText("عنوان")).toHaveValue("");
  });

  it("shows field problems in the form and other refusals as a toast", async () => {
    const fields = vi.fn(async () => ({
      ok: false as const,
      error: { status: 422, title: "ورودی نامعتبر", detail: "شماره", fields: { mobile: "درست نیست" } },
    }));
    renderUI(
      <ActionForm action={fields}>
        <SubmitButton>یک</SubmitButton>
      </ActionForm>,
    );
    await userEvent.setup().click(screen.getByRole("button", { name: "یک" }));
    expect(await screen.findByText("ورودی نامعتبر")).toBeInTheDocument();
    const refused = vi.fn(async () => ({
      ok: false as const,
      error: { status: 403, title: "ممنوع", detail: "فقط مدیر" },
    }));
    renderUI(
      <ActionForm action={refused} success="ok">
        <SubmitButton>دو</SubmitButton>
      </ActionForm>,
    );
    await userEvent.setup().click(screen.getByRole("button", { name: "دو" }));
    await waitFor(() =>
      expect(toast).toHaveBeenCalledWith({ title: "ممنوع", description: "فقط مدیر", tone: "danger" }),
    );
  });

  it("runs a button at once, or after a confirmation", async () => {
    const action = vi.fn(async (data: FormData) => ({ ok: true as const, message: `id=${data.get("id")}` }));
    renderUI(
      <ActionButton action={action} fields={{ id: "bkg_1" }}>
        حاضر شد
      </ActionButton>,
    );
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "حاضر شد" }));
    await waitFor(() => expect(toast).toHaveBeenCalledWith({ title: "id=bkg_1", tone: "success" }));
    const close = vi.fn(async () => ({ ok: true as const }));
    renderUI(
      <ActionButton action={close} success="بسته شد" confirm={{ title: "مطمئنید؟", label: "بله", tone: "danger" }}>
        بستن
      </ActionButton>,
    );
    await user.click(screen.getByRole("button", { name: "بستن" }));
    const dialog = await screen.findByRole("alertdialog");
    await user.click(within(dialog).getByRole("button", { name: "بله" }));
    await waitFor(() => expect(close).toHaveBeenCalledOnce());
    expect(toast).toHaveBeenCalledWith({ title: "بسته شد", tone: "success" });
  });
});

describe("FilterBar", () => {
  it("keeps filters in the URL and drops the cursor", async () => {
    search = new URLSearchParams("cursor=abc&status=booked");
    renderUI(
      <FilterBar
        search="جست‌وجو"
        selects={[{ name: "status", label: "وضعیت", options: [{ value: "booked", label: "وقت گرفته" }] }]}
      />,
    );
    const user = userEvent.setup();
    await user.selectOptions(screen.getByRole("combobox", { name: "وضعیت" }), "");
    expect(replace).toHaveBeenCalledWith("/applications", { scroll: false });
    await user.type(screen.getByRole("searchbox"), "سارا");
    await waitFor(
      () =>
        expect(replace).toHaveBeenLastCalledWith("/applications?status=booked&q=%D8%B3%D8%A7%D8%B1%D8%A7", {
          scroll: false,
        }),
      {
        timeout: 2000,
      },
    );
  });

  it("debounces values", async () => {
    vi.useFakeTimers();
    let seen = "";
    function Probe({ value }: { value: string }) {
      seen = useDebounced(value, 100);
      return null;
    }
    const view = render(<Probe value="a" />);
    view.rerender(<Probe value="ab" />);
    expect(seen).toBe("a");
    await act(async () => {
      vi.advanceTimersByTime(150);
    });
    expect(seen).toBe("ab");
  });
});

describe("RequisitionForm", () => {
  it("lists branches with a share each and opens the new draft after saving", async () => {
    createRequisition.mockResolvedValue({ ok: true, data: { id: "req_7" }, message: "پیش‌نویس ساخته شد" });
    const { container } = renderUI(
      <RequisitionForm
        branches={[
          { id: "br_a", name: "صادقیه" },
          { id: "br_b", name: "تجریش" },
        ]}
        channels={[
          { channel: "resana", name: "Resana", mode: "resana" },
          { channel: "own_channel", name: "Company channel", mode: "own_channel" },
          { channel: "board:divar", name: "Divar", mode: "companion" },
          { channel: "board:jobinja", name: "Jobinja", mode: "companion" },
          { channel: "qr", name: "QR poster", mode: "qr" },
        ]}
      />,
    );
    expect(screen.getByRole("textbox", { name: "تعداد نفر برای شعبه‌ی تجریش" })).toHaveValue("1");
    const user = userEvent.setup();
    await user.type(screen.getByRole("textbox", { name: /عنوان شغل/ }), "صندوقدار");
    const minimum = container.querySelector<HTMLInputElement>('input[name="pay_min"]');
    if (!minimum) throw new Error("no minimum pay field");
    await user.type(minimum, "15000000");
    await user.click(screen.getByRole("button", { name: "ساخت پیش‌نویس" }));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/requisitions/req_7"));
    const sent = createRequisition.mock.calls[0]?.[0] as FormData;
    expect(sent.get("title")).toBe("صندوقدار");
    expect(sent.getAll("channels")).toEqual(["resana", "own_channel", "qr", "board:divar"]);
    const boards = screen.getByRole("group", { name: "سایت‌های کاریابی" });
    expect(within(boards).getAllByRole("checkbox")).toHaveLength(2);
    expect(screen.getAllByText(/مرورگر وصل‌شده آگهی را با حساب خود شرکت/)).toHaveLength(1);
    expect(screen.queryByText(/راهنمای انتشار|Guided posting/)).toBeNull();
  });

  it("offers the job boards a person posts by hand on Core v2 in their own group", () => {
    renderUI(
      <RequisitionForm
        branches={[{ id: "br_a", name: "صادقیه" }]}
        channels={[
          { channel: "resana", name: "Resana", mode: "resana" },
          { channel: "board:bale", name: "Bale channel", mode: "api" },
          { channel: "board:divar", name: "Divar", mode: "guided_manual" },
          { channel: "board:jobinja", name: "Jobinja", mode: "guided_manual" },
        ]}
      />,
    );
    const boards = screen.getByRole("group", { name: "سایت‌های کاریابی" });
    expect(within(boards).getAllByRole("checkbox")).toHaveLength(2);
    expect(screen.queryByText(/مرورگر وصل‌شده آگهی را با حساب خود شرکت/)).toBeNull();
    expect(within(boards).getByText(/یک نفر باید آن را منتشر کند و «منتشر کردم»/)).toBeInTheDocument();
  });
});
