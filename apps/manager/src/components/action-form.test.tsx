import { Toaster } from "@resana/ui/toast";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NextIntlClientProvider } from "next-intl";
import { renderToString } from "react-dom/server";
import { beforeEach, describe, expect, it } from "vitest";
import type { ActionResult } from "@/lib/action-result";
import { MESSAGES, renderUI } from "@/test/intl";
import { ActionButton, ActionDetails, ActionForm, SubmitButton, useFieldError } from "./action-form";

/** An action that records the form the component hands over and answers as told. */
function recorder<T>(answer: (form: FormData) => ActionResult<T>) {
  const seen: FormData[] = [];
  const action = async (form: FormData) => {
    seen.push(form);
    return answer(form);
  };
  return { action, seen };
}

beforeEach(() => {
  Element.prototype.hasPointerCapture ??= () => false;
  Element.prototype.scrollIntoView ??= () => {};
});

describe("ActionForm and ActionButton", () => {
  it("disables native actions until their handlers are ready", () => {
    const { action } = recorder(() => ({ ok: true }));
    const controls = (
      <ActionDetails>
        <summary>Options</summary>
        <ActionButton action={action}>Delete</ActionButton>
      </ActionDetails>
    );
    const root = document.createElement("div");
    root.innerHTML = renderToString(
      <NextIntlClientProvider locale="en" messages={MESSAGES.en} timeZone="Asia/Tehran">
        {controls}
      </NextIntlClientProvider>,
    );
    expect(root.querySelector("details")).toHaveAttribute("inert");
    expect(root.querySelector("button")).toBeDisabled();
    const { container } = renderUI(controls, "en");
    expect(container.querySelector("details")).not.toHaveAttribute("inert");
    expect(container.querySelector("button")).toBeEnabled();
  });

  it("submits once with a stable idempotency key, toasts and resets", async () => {
    const { action, seen } = recorder(() => ({ ok: true, message: "ثبت شد" }));
    const done: unknown[] = [];
    renderUI(
      <>
        <Toaster />
        <ActionForm action={action} onSuccess={(result) => done.push(result)} reset aria-label="فرم">
          <label>
            عنوان <input name="title" />
          </label>
          <SubmitButton>ارسال</SubmitButton>
        </ActionForm>
      </>,
    );
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("عنوان"), "انباردار");
    await user.click(screen.getByRole("button", { name: "ارسال" }));
    await waitFor(() => expect(done).toHaveLength(1));
    expect(seen).toHaveLength(1);
    expect(seen[0]?.get("title")).toBe("انباردار");
    expect(String(seen[0]?.get("_idem"))).toMatch(/^[0-9a-f-]{36}$/);
    expect(await screen.findByText("ثبت شد")).toBeInTheDocument();
    expect(screen.getByLabelText("عنوان")).toHaveValue("");
    await user.click(screen.getByRole("button", { name: "ارسال" }));
    await waitFor(() => expect(seen).toHaveLength(2));
    expect(seen[1]?.get("_idem")).not.toBe(seen[0]?.get("_idem")); // a new key after success
  });

  it("does not take focus back after someone leaves while validation is pending", async () => {
    let finish!: (value: ActionResult) => void;
    const result = new Promise<ActionResult>((resolve) => {
      finish = resolve;
    });
    function Input() {
      return <input aria-label="Amount" aria-invalid={!!useFieldError("amount")} />;
    }
    renderUI(
      <>
        <ActionForm action={() => result}>
          <Input />
          <SubmitButton>Save</SubmitButton>
        </ActionForm>
        <input aria-label="Other work" />
      </>,
      "en",
    );
    const user = userEvent.setup();
    const other = screen.getByLabelText("Other work");
    await user.click(screen.getByRole("button", { name: "Save" }));
    await user.click(other);
    finish({ ok: false, error: { status: 422, title: "Check amount", fields: { amount: "Enter digits" } } });
    await screen.findByText("Check amount");
    expect(screen.getByLabelText("Amount")).toHaveAttribute("aria-invalid", "true");
    expect(other).toHaveFocus();
  });

  it("keeps the key after a refusal, shows field problems in the form and others as a toast", async () => {
    const fields = recorder(() => ({
      ok: false,
      error: { status: 422, title: "ورودی نامعتبر", detail: "شماره", fields: { mobile: "درست نیست" } },
    }));
    renderUI(
      <>
        <Toaster />
        <ActionForm action={fields.action}>
          <SubmitButton>یک</SubmitButton>
        </ActionForm>
      </>,
    );
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "یک" }));
    expect(await screen.findByText("ورودی نامعتبر")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "یک" }));
    await waitFor(() => expect(fields.seen).toHaveLength(2));
    expect(fields.seen[1]?.get("_idem")).toBe(fields.seen[0]?.get("_idem")); // the retry is the same request
    const refused = recorder(() => ({ ok: false, error: { status: 403, title: "ممنوع", detail: "فقط مدیر" } }));
    renderUI(
      <ActionForm action={refused.action} success="ok">
        <SubmitButton>دو</SubmitButton>
      </ActionForm>,
    );
    await user.click(screen.getByRole("button", { name: "دو" }));
    expect(await screen.findByText("ممنوع")).toBeInTheDocument();
    expect(screen.getByText("فقط مدیر")).toBeInTheDocument();
  });

  it("runs a button at once, or after a confirmation", async () => {
    const now = recorder((form) => ({ ok: true, message: `id=${form.get("id")}` }));
    renderUI(
      <>
        <Toaster />
        <ActionButton action={now.action} fields={{ id: "bkg_1" }}>
          حاضر شد
        </ActionButton>
      </>,
    );
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "حاضر شد" }));
    expect(await screen.findByText("id=bkg_1")).toBeInTheDocument();
    const close = recorder(() => ({ ok: true }));
    renderUI(
      <ActionButton
        action={close.action}
        success="بایگانی شد"
        confirm={{ title: "مطمئنید؟", label: "بله", tone: "danger" }}
      >
        بایگانی
      </ActionButton>,
    );
    await user.click(screen.getByRole("button", { name: "بایگانی" }));
    expect(close.seen).toHaveLength(0); // nothing happens before the confirmation
    const dialog = await screen.findByRole("alertdialog");
    await user.click(within(dialog).getByRole("button", { name: "بله" }));
    await waitFor(() => expect(close.seen).toHaveLength(1));
    expect(await screen.findByText("بایگانی شد")).toBeInTheDocument();
  });
});
