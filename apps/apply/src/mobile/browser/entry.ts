import { mountScene } from "@resana/ui/iso/engine";
import { THEME_COOKIE } from "@resana/ui/theme-script";

function menu(button: HTMLButtonElement) {
  const list = document.getElementById(button.getAttribute("aria-controls")!);
  if (!list) return;
  const options = [...list.querySelectorAll<HTMLElement>('[role^="menuitem"]')];
  if (!options.length) return;
  function show(open: boolean, index = 0) {
    list!.hidden = !open;
    button.setAttribute("aria-expanded", String(open));
    if (open) options[index]?.focus();
  }
  function close() {
    show(false);
    button.focus();
  }
  button.addEventListener("click", () => show(!!list.hidden));
  document.addEventListener("keydown", (event) => {
    if (!list.contains(document.activeElement) && document.activeElement !== button) return;
    if (event.key === "Escape" && !list.hidden) {
      event.preventDefault();
      close();
      return;
    }
    if (!["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) return;
    event.preventDefault();
    const i = options.findIndex((item) => item === document.activeElement);
    const end = options.length - 1;
    const next =
      event.key === "Home"
        ? 0
        : event.key === "End"
          ? end
          : event.key === "ArrowUp"
            ? i <= 0
              ? end
              : i - 1
            : (i + 1) % options.length;
    show(true, next);
  });
  const dismiss = (event: Event) => {
    if (!list.hidden && event.target instanceof Node && !list.contains(event.target) && !button.contains(event.target))
      show(false);
  };
  document.addEventListener("focusin", dismiss);
  document.addEventListener("click", dismiss);
  list.addEventListener("click", (event) => {
    if (event.target instanceof Element && event.target.closest("button[data-mode]")) close();
  });
  button.disabled = false;
}

function appearance() {
  const toggle = document.querySelector<HTMLButtonElement>("#theme");
  if (!toggle) return;
  const media = matchMedia("(prefers-color-scheme: dark)");
  const options = document.querySelectorAll<HTMLButtonElement>("#appearance [data-mode]");
  const saved = document.cookie
    .split("; ")
    .find((item) => item.startsWith(THEME_COOKIE + "="))
    ?.split("=")[1];
  let current = saved === "light" || saved === "system" ? saved : "dark";
  function apply() {
    toggle!.dataset.theme = current;
    document.documentElement.dataset.theme = current === "system" ? (media.matches ? "dark" : "light") : current;
    for (const item of options) item.setAttribute("aria-checked", String(current === item.dataset.mode));
  }
  for (const item of options)
    item.addEventListener("click", () => {
      current = item.dataset.mode!;
      document.cookie = THEME_COOKIE + "=" + current + "; path=/; max-age=31536000; samesite=lax";
      apply();
    });
  media.addEventListener("change", apply);
  apply();
}

appearance();
for (const toggle of document.querySelectorAll<HTMLButtonElement>(".applicant-controls button[aria-haspopup=menu]"))
  menu(toggle);

function syncAnchor() {
  for (const link of document.querySelectorAll<HTMLAnchorElement>("#locales a"))
    link.setAttribute("href", link.pathname + link.search + location.hash);
}
syncAnchor();
window.addEventListener("hashchange", syncAnchor);

// Preserve all successful controls, including the button that triggered Save.
// A double tap must not ask for two codes or submit the same answers twice.
for (const form of document.forms) {
  form.addEventListener("submit", (event) => {
    if (form.getAttribute("aria-busy") === "true") {
      event.preventDefault();
      return;
    }
    form.setAttribute("aria-busy", "true");
    window.setTimeout(() => form.removeAttribute("aria-busy"), 15000);
  });
}
window.addEventListener("pagehide", (event) => {
  if (event.persisted && document.querySelector('meta[name="robots"]')) document.body.hidden = true;
});
window.addEventListener("pageshow", (event) => {
  if (!event.persisted) return;
  if (document.body.hidden) {
    location.replace(location.href);
    return;
  }
  for (const form of document.forms) form.removeAttribute("aria-busy");
});

// If this optional module does not load, the labelled native date input still
// posts the same ISO date. Do not delay typing while the calendar is loading.
const calendar = document.querySelector<HTMLElement>("[data-calendar]");
if (calendar) void import("./calendar").then(({ attach }) => attach(calendar)).catch(() => undefined);

for (const svg of document.querySelectorAll<SVGSVGElement>("svg[data-figure]")) {
  const scene = JSON.parse(svg.dataset.figure!);
  mountScene(svg, scene);
}
