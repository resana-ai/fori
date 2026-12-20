/** @jsxImportSource hono/jsx */
"use no memo";

import type { Child, JSX } from "hono/jsx";
import { raw } from "hono/html";
import { getLocale, getTranslations } from "next-intl/server";
import { renderScene } from "@resana/ui/iso/engine";
import { deviceScene, type Device } from "@resana/ui/iso/devices";
import { CalendarDays, Check, ChevronLeft, ChevronRight, Hash, KeyRound, Phone, UserRound, X } from "./icons";

type Section = { children?: Child; className?: string; id?: string; tone?: string; as?: string; role?: string };
export function mapLink(value?: string | null) {
  if (!value || !URL.canParse(value)) return;
  const url = new URL(value);
  if ((url.protocol === "https:" || url.protocol === "http:") && !url.username && !url.password) return url.href;
}

export type BadgeTone = "neutral" | "info" | "warning" | "product";

export const Card = ({ className = "", id, children }: Section) => (
  <section id={id} className={"card " + className}>
    {children}
  </section>
);
export const CardContent = ({ className = "", children }: Section) => <div className={className}>{children}</div>;
export const CardHeader = ({ className = "", children }: Section) => <div className={className}>{children}</div>;
export const CardTitle = ({ className = "", children }: Section) => <h2 className={className}>{children}</h2>;
export const Badge = ({ children }: Section) => <span className="badge">{children}</span>;
export const Alert = ({ children, role, className }: Section) => (
  <div data-slot="alert" className={"alert " + (className ?? "")} role={role}>
    {children}
  </div>
);

type ButtonProps = Section & {
  asChild?: boolean;
  variant?: string;
  block?: boolean;
  size?: string;
  type?: "submit";
  name?: string;
  value?: string;
  formNoValidate?: boolean;
};
export function Button({
  children,
  asChild,
  variant,
  className = "",
  block,
  size,
  type,
  name,
  value,
  formNoValidate,
}: ButtonProps) {
  const outlined = variant === "outline" || variant === "danger-ghost";
  const style = ["btn", outlined ? "outline" : "", block ? "block" : "", size === "sm" ? "sm" : "", className].join(
    " ",
  );
  if (asChild) return <div className={style}>{children}</div>;
  return (
    <button data-slot="button" className={style} type={type} name={name} value={value} formNoValidate={formNoValidate}>
      {children}
    </button>
  );
}
export const Input = ({ ltr, ...rest }: JSX.IntrinsicElements["input"] & { ltr?: boolean }) => (
  <input data-slot="input" dir={ltr ? "ltr" : undefined} {...rest} />
);
export const Textarea = ({ children, ...rest }: JSX.IntrinsicElements["textarea"]) => (
  <textarea {...rest}>{children}</textarea>
);
type FieldProps = Section & {
  label: string;
  hint?: string;
  required?: boolean;
  optional?: boolean;
  icon?: "phone" | "code" | "name" | "number";
};
export function Field({ children, label, hint, required, icon }: FieldProps) {
  const Sign = icon ? { phone: Phone, code: KeyRound, name: UserRound, number: Hash }[icon] : null;
  return (
    <label className="field">
      <span>
        {Sign ? <Sign /> : null}
        {label}
        {required ? <span aria-hidden="true"> *</span> : null}
      </span>
      {children}
      {hint ? <small>{hint}</small> : null}
    </label>
  );
}

/** The native date input remains authoritative with and without the optional calendar. */
export async function DateField({
  label,
  hint,
  name,
  initial,
}: {
  label: string;
  hint: string;
  name: string;
  initial?: string;
}) {
  const t = await getTranslations("apply");
  return (
    <div className="field" data-calendar>
      <label htmlFor={name}>
        {label}
        <small>({t("optional")})</small>
      </label>
      <input id={name} aria-describedby={name + "-hint"} name={name + "_native"} value={initial} type="date" />
      <button type="button" className="date-trigger" aria-haspopup="dialog" aria-controls="calendar" hidden>
        <CalendarDays />
        <span>{t("calendar")}</span>
      </button>
      <small id={name + "-hint"}>{hint}</small>
      <dialog id="calendar" aria-label={t("calendar")}>
        <div className="flex items-center justify-between">
          <button type="button" data-prev aria-label={t("previousMonth")}>
            <ChevronLeft />
          </button>
          <strong aria-live="polite"></strong>
          <button type="button" data-next aria-label={t("nextMonth")}>
            <ChevronRight />
          </button>
        </div>
        <div className="days"></div>
        <div className="flex items-center justify-between">
          <button type="button" data-today>
            {t("today")}
          </button>
          <button type="button" data-clear>
            {t("clear")}
          </button>
          <button type="button" data-close aria-label={t("close")}>
            <X />
          </button>
        </div>
      </dialog>
    </div>
  );
}

export function PageTitle({ children, className = "", device }: Section & { device: Device }) {
  const scene = deviceScene([device]);
  return (
    <div className="page-title">
      <h1 className={className}>{children}</h1>
      <svg className="iso-scene" data-figure={JSON.stringify(scene)} viewBox="0 0 480 372" aria-hidden="true">
        {raw(renderScene(scene))}
      </svg>
    </div>
  );
}
export function Steps({
  steps,
  current,
  locale,
}: {
  steps: { id: string; label: string }[];
  current: number;
  locale: string;
}) {
  return (
    <ol data-slot="steps">
      {steps.map(({ label, id }, i) => (
        <li key={id} aria-current={i === current ? "step" : undefined}>
          <span>{i < current ? <Check /> : (i + 1).toLocaleString(locale)}</span>
          <p>{label}</p>
        </li>
      ))}
    </ol>
  );
}

/** Use a normal, localized document navigation. The destination may be an
 * interactive Next page (an upload, an offer or a one-time link). */
export async function AppLink({ children, href, className }: Section & { href: string }) {
  const prefix = (await getLocale()) === "en" ? "/en" : "";
  const path = prefix && (href === "/" || href.startsWith("/#")) ? href.slice(1) : href;
  return (
    <a href={prefix + path} className={className}>
      {children}
    </a>
  );
}
