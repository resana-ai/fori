import { expect, type Page, test } from "@playwright/test";
import fa from "../src/i18n/messages/fa.json" with { type: "json" };
import { applicant, asOwner, expectAccessible, fictionalName, signIn } from "./helpers";

/**
 * The console's actions end to end: each server action posts to Fori's API, which works on Resana
 * Core. The scene (an applicant, a booking) is set on the public API as an applicant would; the
 * staff side is played in the browser. These write data, so they run once (desktop-fa only, see
 * playwright.config.ts).
 */

const toast = (page: Page, text: string) => expect(page.getByRole("status").filter({ hasText: text }).first());

test("HQ drafts a requisition, sees the API's refusal, then opens, pauses, resumes, closes and copies it", async ({
  page,
}) => {
  const title = `انباردار ${fictionalName()}`;
  await signIn(page, "hq", "/requisitions/new");
  const form = page.getByRole("form", { name: fa.requisitions.form.title });
  await expect(form).not.toHaveAttribute("inert", "");
  await form.locator("input[name=title]").fill(title);
  const minimum = form.locator("input[name=pay_min]");
  await minimum.fill("ده میلیون");
  await form.getByRole("button", { name: fa.requisitions.form.submit }).click();
  await expect(minimum).toBeFocused();
  await expect(minimum).toHaveAccessibleDescription(fa.requisitions.form.payNumber);
  await expect(minimum).toHaveValue("ده میلیون");
  await minimum.fill("۱۵٬۰۰۰٬۰۰۰"); // Persian digits, in Toman
  // The API requires at least one branch. The failed request keeps the corrected amount.
  await form.getByRole("button", { name: fa.requisitions.form.submit }).click();
  await expect(minimum).not.toHaveAttribute("aria-invalid", "true");
  await expect(form.getByRole("alert")).toBeVisible();
  await expect(minimum).toHaveValue("۱۵٬۰۰۰٬۰۰۰");
  await expect(form.locator("input[name=title]")).toHaveValue(title);
  await form.locator("input[name=pay_max]").fill("18000000");
  await form.locator("input[name=shift_1_name]").fill("عصر");
  for (const [part, hour] of Object.entries({ start: "15", end: "23" })) {
    const time = form.locator(`[data-slot=field]:has(input[name=shift_1_${part}])`);
    await time.getByTitle("ساعت").selectOption(hour);
    await time.getByRole("combobox", { name: "دقیقه" }).selectOption("00");
    await expect(time.locator("input")).toHaveValue(`${hour}:00`);
  }
  await form.locator("input[name=min_shifts]").fill("۳");
  // each branch row: its checkbox (labelled with the branch's name) and its headcount
  const branches = form.locator("div:has(> input[name^='headcount_'])");
  await branches.nth(0).getByRole("checkbox").check();
  await branches.nth(1).getByRole("checkbox").check();
  await form.getByRole("button", { name: fa.requisitions.form.submit }).click();
  await page.waitForURL(/\/requisitions\/req_/);
  await expect(page.getByRole("heading").filter({ hasText: title })).toBeVisible();
  await expect(page.getByText("۱۵٬۰۰۰٬۰۰۰").first()).toBeVisible();
  await expect(page.getByText("عصر").first()).toBeVisible();
  await expectAccessible(page);

  const steps = fa.requisitions.steps;
  await page.getByRole("button", { name: steps.open }).click();
  await toast(page, fa.requisitions.toast.open).toBeVisible();
  await page.getByRole("button", { name: steps.pause }).click();
  await toast(page, fa.requisitions.toast.pause).toBeVisible();
  await page.getByRole("button", { name: steps.resume }).click();
  await toast(page, fa.requisitions.toast.resume).toBeVisible();
  // (each toast has a "close" button of its own)
  await page.getByRole("main").getByRole("button", { name: steps.close }).click();
  await page.getByRole("alertdialog").getByRole("button", { name: steps.close }).click();
  await toast(page, fa.requisitions.toast.close).toBeVisible();
  await page.getByRole("button", { name: steps.duplicate }).click();
  await toast(page, fa.requisitions.toast.duplicate).toBeVisible();
});

test("a branch manager checks people in by their code and by name, and undoes one", async ({ page, request }) => {
  const first = await applicant(request, { book: true });
  const second = await applicant(request, { book: true });
  expect(second.slotId).toBe(first.slotId);
  await signIn(page, "owner", `/today/${first.slotId}`);
  const rowOf = (name: string) => page.getByRole("row").filter({ hasText: name.split(" ")[0] });
  await expect(rowOf(first.name)).toBeVisible();
  await expectAccessible(page);

  const byCode = page.getByRole("form", { name: fa.today.checkInTitle });
  // the code as the applicant reads it out, in Persian digits
  const persian = (first.checkinCode ?? "").replace(/\d/g, (d) => "۰۱۲۳۴۵۶۷۸۹"[Number(d)] ?? d);
  await byCode.locator("input[name=code]").fill(persian);
  await byCode.getByRole("button", { name: fa.today.checkIn }).click();
  await toast(page, fa.today.toast.checkedIn).toBeVisible();
  await expect(rowOf(first.name)).toContainText(fa.status.attended);

  await rowOf(second.name).getByRole("button", { name: fa.today.checkIn }).click();
  await expect(rowOf(second.name)).toContainText(fa.status.attended);
  await rowOf(second.name).getByRole("button", { name: fa.today.undo }).click();
  await toast(page, fa.today.toast.undone).toBeVisible();
  await expect(rowOf(second.name).getByRole("button", { name: fa.today.checkIn })).toBeVisible();
});

test("a recruiter rejects only with a reason, writes a note, undoes, offers, and sends exactly the reviewed offer", async ({
  page,
  request,
}) => {
  const person = await applicant(request, { book: true });
  await asOwner(request, "POST", `/v1/slots/${person.slotId}/check-in`, { code: person.checkinCode });
  await signIn(page, "owner", `/applications/${person.applicationId}`);
  await expect(page.getByText(person.name).first()).toBeVisible();

  const notes = page.getByRole("form", { name: fa.applications.addNote });
  await expect(notes).not.toHaveAttribute("inert", "");
  await notes.locator("textarea[name=body]").fill(" خوش‌برخورد و دقیق ");
  await expect(notes.locator("textarea[name=body]")).toHaveValue(" خوش‌برخورد و دقیق ");
  await notes.getByRole("button", { name: fa.applications.save }).click();
  await toast(page, fa.applications.toast.noted).toBeVisible();
  await expect(page.locator("#applicant-notes li").getByText("خوش‌برخورد و دقیق", { exact: true })).toBeVisible();
  await expect(notes.locator("textarea[name=body]")).toHaveValue("");

  const decide = fa.applications.decide;
  await page.locator("summary").filter({ hasText: decide.reject }).click();
  const reject = page.getByRole("form", { name: decide.reject });
  await reject.locator("select[name=reason_code]").selectOption("other");
  await expect(reject.locator("textarea[name=note]")).toHaveAttribute("required", ""); // «other» needs a note
  await reject.locator("select[name=reason_code]").selectOption("shift_mismatch");
  await expect(reject.locator("textarea[name=note]")).not.toHaveAttribute("required", "");
  await reject.getByRole("button", { name: decide.reject }).click();
  await toast(page, fa.applications.toast.decided.reject).toBeVisible();
  await page.getByRole("button", { name: fa.applications.undo }).first().click();
  await toast(page, fa.applications.toast.undone).toBeVisible();

  await page.getByRole("button", { name: decide.draftOffer, exact: true }).click();
  await toast(page, fa.applications.toast.decided.offer).toBeVisible();

  await page.goto("/offers");
  const send = page.getByRole("form", { name: fa.offers.readyTitle });
  const first = person.name.split(" ")[0] ?? person.name;
  const lastFour = person.phone.slice(-4).replace(/\d/g, (d) => "۰۱۲۳۴۵۶۷۸۹"[Number(d)] ?? d);
  const draft = send.getByRole("listitem").filter({ hasText: "…" + lastFour });
  await expect(draft.getByRole("figure")).toContainText(fa.offers.preview);
  const reviewed = draft.getByRole("checkbox", { name: fa.offers.select.replace("{name}", first), exact: true });
  await expect(send.getByRole("checkbox", { checked: true })).toHaveCount(0);
  await reviewed.check();
  await expect(send.locator("input[name=expected_count]")).toHaveValue("1");
  await send.getByRole("button", { name: /ارسال ۱ پیشنهاد/ }).click();
  await toast(page, "۱ پیشنهاد در صف ارسال است").toBeVisible();
  const row = page.getByRole("row").filter({ hasText: first });
  await expect(row).toContainText(fa.status.sent);
  await row.getByRole("button", { name: fa.offers.withdraw }).click();
  await toast(page, fa.offers.toast.withdrawn).toBeVisible();
});

test("an applicant's message is answered with a ready reply and the thread is closed", async ({ page, request }) => {
  const person = await applicant(request);
  const asked = await request.post(
    `${process.env.API_URL ?? "http://localhost:8000"}/v1/public/applications/${person.token}/messages`,
    { data: { text: "سلام، آدرس شعبه کجاست؟" } },
  );
  expect(asked.ok(), await asked.text()).toBeTruthy();
  await signIn(page, "owner", "/inbox");
  await page
    .getByRole("link", { name: new RegExp(person.name.split(" ")[0] ?? "") })
    .first()
    .click();
  await expect(page.getByText("سلام، آدرس شعبه کجاست؟")).toBeVisible();
  await expectAccessible(page);
  const reply = page.getByRole("form", { name: fa.inbox.reply });
  await reply.locator("select[name=template]").selectOption("address");
  await reply.getByRole("button", { name: fa.inbox.reply }).click();
  await toast(page, fa.inbox.toast.replied).toBeVisible();
  await page.getByRole("button", { name: fa.inbox.close }).click();
  await toast(page, fa.inbox.toast.closed).toBeVisible();
});

test("a review the applicant asked for is done from the task list, another waits until tomorrow", async ({
  page,
  request,
}) => {
  const base = process.env.API_URL ?? "http://localhost:8000";
  for (const person of [await applicant(request), await applicant(request)]) {
    const asked = await request.post(`${base}/v1/public/applications/${person.token}/human-review`, {
      data: { reason: "شیفت عصر را هم می‌توانم" },
    });
    expect(asked.ok(), await asked.text()).toBeTruthy();
  }
  await signIn(page, "owner", "/tasks");
  const reviews = page.getByRole("listitem").filter({ hasText: fa.tasks.kinds.human_review });
  await expect(reviews.first()).toBeVisible();
  const before = await reviews.count();
  await reviews.first().getByRole("button", { name: fa.tasks.complete }).click();
  await toast(page, fa.tasks.toast.done).toBeVisible();
  await reviews.first().getByRole("button", { name: fa.tasks.snooze }).click();
  await toast(page, fa.tasks.toast.snoozed).toBeVisible();
  await page.reload();
  await expect(reviews).toHaveCount(before - 2);
});

test("filters live in the address, and a missing application is a 404", async ({ page }) => {
  await signIn(page, "owner", "/applications");
  const status = page.getByRole("combobox", { name: fa.applications.allStatuses, exact: true });
  await status.selectOption("booked");
  await page.waitForURL(/status=booked/);
  await expect(status).toHaveValue("booked");
  expect(new URL(page.url()).searchParams.get("cursor")).toBeNull();
  await page.goto("/applications/app_does_not_exist");
  await expect(page.getByText(fa.errors.notFoundTitle)).toBeVisible();
});
