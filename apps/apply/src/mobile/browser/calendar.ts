import {
  isoToJalali,
  JALALI_MONTHS_EN,
  JALALI_MONTHS_FA,
  jalaliMonthLength,
  jalaliToIso,
  jalaliWeekday,
  todayIsoInTehran,
  WEEKDAYS_EN,
  WEEKDAYS_FA,
} from "@resana/ui/jalali";

/** Shares the workspace calendar arithmetic, without React hydration. */
export function attach(root: HTMLElement) {
  const input = root.querySelector<HTMLInputElement>("input[type=date]")!;
  const trigger = root.querySelector<HTMLButtonElement>(".date-trigger")!;
  const text = trigger.querySelector("span")!;
  const placeholder = text.textContent;
  const dialog = root.querySelector("dialog")!;
  const heading = dialog.querySelector("strong")!;
  const days = dialog.querySelector<HTMLElement>(".days")!;
  if (typeof dialog.showModal !== "function") return;
  const fa = document.documentElement.lang === "fa";
  const months = fa ? JALALI_MONTHS_FA : JALALI_MONTHS_EN;
  const weekday = fa ? WEEKDAYS_FA : WEEKDAYS_EN;
  const digits = new Intl.NumberFormat(fa ? "fa" : "en", { useGrouping: false });
  const today = todayIsoInTehran();
  let focused = input.value || today;
  function label(iso: string) {
    const { jy, jm, jd } = isoToJalali(iso);
    return [digits.format(jd), months[jm - 1], digits.format(jy)].join(" ");
  }
  function write(value: string) {
    input.value = value;
    text.textContent = value ? label(value) : placeholder;
    input.dispatchEvent(new Event("change", { bubbles: true }));
    dialog.close();
  }
  function reveal(iso: string, focus = true) {
    const { jy, jm } = isoToJalali(iso);
    if (jy <= 0 || jy >= 3177) return;
    focused = iso;
    heading.textContent = months[jm - 1] + " " + digits.format(jy);
    days.replaceChildren();
    for (const name of weekday) {
      const day = document.createElement("span");
      day.textContent = name;
      day.setAttribute("aria-hidden", "true");
      days.append(day);
    }
    for (let i = 0; i < jalaliWeekday(jy, jm, 1); i++) days.append(document.createElement("span"));
    const count = jalaliMonthLength(jy, jm);
    for (let i = 1; i <= count; i++) {
      const value = jalaliToIso(jy, jm, i);
      const day = document.createElement("button");
      day.type = "button";
      day.textContent = digits.format(i);
      day.dataset.iso = value;
      day.tabIndex = value === focused ? 0 : -1;
      day.setAttribute("aria-label", label(value));
      day.setAttribute("aria-pressed", String(input.value === value));
      if (value === today) day.setAttribute("aria-current", "date");
      day.addEventListener("click", () => write(value));
      day.addEventListener("focus", () => {
        focused = value;
      });
      days.append(day);
    }
    if (focus) days.querySelector<HTMLButtonElement>('button[tabindex="0"]')?.focus();
  }
  function changeMonth(delta: number, focus: boolean) {
    const { jy, jm, jd } = isoToJalali(focused);
    const index = jy * 12 + jm - 1 + delta;
    const y = Math.floor(index / 12),
      m = (index % 12) + 1;
    if (y <= 0 || y >= 3177) return;
    reveal(jalaliToIso(y, m, Math.min(jd, jalaliMonthLength(y, m))), focus);
  }
  days.addEventListener("keydown", (event) => {
    const { jy, jm, jd } = isoToJalali(focused);
    const dow = jalaliWeekday(jy, jm, jd);
    const moves: Record<string, number> = {
      ArrowLeft: fa ? 1 : -1,
      ArrowRight: fa ? -1 : 1,
      ArrowUp: -7,
      ArrowDown: 7,
      Home: -dow,
      End: 6 - dow,
    };
    if (event.key === "PageUp" || event.key === "PageDown") {
      event.preventDefault();
      changeMonth(event.key === "PageUp" ? -1 : 1, true);
      return;
    }
    const delta = moves[event.key];
    if (delta === undefined) return;
    event.preventDefault();
    const date = new Date(focused + "T00:00:00Z");
    date.setUTCDate(date.getUTCDate() + delta);
    reveal(date.toISOString().slice(0, 10));
  });
  dialog.addEventListener("close", () => trigger.focus());
  trigger.addEventListener("click", () => {
    dialog.showModal();
    reveal(input.value || today);
  });
  dialog.querySelector("[data-prev]")!.addEventListener("click", () => changeMonth(-1, false));
  dialog.querySelector("[data-next]")!.addEventListener("click", () => changeMonth(1, false));
  dialog.querySelector("[data-today]")!.addEventListener("click", () => write(today));
  dialog.querySelector("[data-clear]")!.addEventListener("click", () => write(""));
  dialog.querySelector("[data-close]")!.addEventListener("click", () => dialog.close());
  if (input.value) text.textContent = label(input.value);
  trigger.id = input.id + "-open";
  const hint = input.getAttribute("aria-describedby");
  if (hint) trigger.setAttribute("aria-describedby", hint);
  const caption = root.querySelector("label")!;
  caption.htmlFor = trigger.id;
  caption.id = trigger.id + "-label";
  text.id = trigger.id + "-value";
  trigger.setAttribute("aria-labelledby", caption.id + " " + text.id);
  trigger.hidden = false;
  input.hidden = true;
}
