"use client";

import { navigateResources } from "./resource-keys";
import { PanelReview, type ReviewKey } from "./panel-review";
import { type Device, deviceScene } from "@resana/ui/iso/devices";
import { mountScene, renderScene, VIEW } from "@resana/ui/iso/engine";
import { IsoPicture } from "@resana/ui/iso/picture";
import { useLocale } from "next-intl";
import { Maximize2, X, Braces, ChevronDown, ArrowUpRight, Inbox, Mic, Store, CalendarCheck, Clock } from "lucide-react";
import { useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { chapters } from "./feature-chapters";
import styles from "./hiring-scene.module.css";

const copy = {
  en: [
    "Staff every branch, shift by shift",
    "Open positions across locations, book group interviews and follow each new hire through their first day.",
    "For branch managers",
    ["Branches", "Plan openings for each location and shift."],
    ["Interviews", "Set group capacity and let applicants book a time."],
    ["First day", "Confirm attendance and keep each branch up to date."],
  ],
  fa: [
    "برای هر شعبه، نیروی هر شیفت",
    "یک موقعیت را برای چند شعبه باز کنید، وقت مصاحبه گروهی بدهید و تا روز اول کار کنار نیروی تازه باشید.",
    "ویژه مدیران شعب",
    ["نیاز شعبه‌ها", "تعداد نیروی مورد نیاز هر شعبه و شیفت را مشخص کنید."],
    ["رزرو مصاحبه", "ظرفیت گروه را تعیین کنید تا متقاضیان زمان مناسب را انتخاب کنند."],
    ["روز اول کار", "حضور نیروی تازه را ثبت کنید و وضعیت ظرفیت استخدام را ببینید."],
  ],
} as const;

const stories = {
  en: [
    "From an open shift to a new teammate",
    "Set a target for each branch",
    "A café might need two people at opening and one at night. Record each shift and location under a single requisition to see where the team still needs help.",
    "Give each applicant a time",
    "Share the branch link or print a QR code. Applicants choose an available interview slot that fits their day, and managers can check the list before the group arrives.",
    "Keep the next shift covered",
    "Mark attendance and record the decision at the branch. When a hire is confirmed, the head office can see the staffing plan change for that location.",
    "Plan hiring across your branches",
  ],
  fa: [
    "از شیفت خالی تا روز اول کار",
    "ظرفیت هر شعبه را جدا ببینید",
    "شاید یک کافه برای صبح دو نفر و برای عصر یک نفر بخواهد. نیاز هر شیفت و شعبه را در یک درخواست ثبت کنید تا کمبود نیرو به تفکیک مشخص باشد.",
    "به هر متقاضی وقت بدهید",
    "لینک شعبه را بفرستید یا کد QR را روی پوستر چاپ کنید. متقاضی از بین زمان‌های خالی انتخاب می‌کند و مدیر شعبه پیش از مصاحبه فهرست گروه را می‌بیند.",
    "وضعیت شیفت را به‌روز نگه دارید",
    "حضور و نتیجه مصاحبه را در شعبه ثبت کنید. وقتی استخدام قطعی شد، ستاد می‌تواند تغییر ظرفیت همان شعبه را در برنامه تأمین نیرو ببیند.",
    "برای استخدام شعبه‌ها برنامه بریزید",
  ],
} as const;

const icons = [Store, CalendarCheck, Clock] as const;

// Stable, task-specific models. Their numbered parts keep the existing labels and actions.
const compose = (...devices: [Device, Device, Device]) =>
  deviceScene(devices.map((device, index) => ({ id: String(index), device })));
const scene = compose("campus", "booking", "people");
const panelScenes = {
  fori_branch: compose("campus", "calendar", "approval"),
  fori_branches: compose("network", "availability", "people"),
  offer_checks: compose("cardfile", "interview", "contract"),
  staffing: compose("campus", "availability", "report"),
  pipeline_insights: compose("campus", "workflow", "report"),
} satisfies Record<ReviewKey, ReturnType<typeof deviceScene>>;
const isStep = (id: string | null): id is string => id !== null && /^[0-2]$/.test(id);
const stations = ["campus", "availability", "booking", "identity"] as const;
const guideDevices = ["campus", "board", "cardfile", "booking"] as const;
export const chaptersPicture = deviceScene(guideDevices.map((device, index) => ({ id: String(index), device })));
const single = (device: Device) => {
  const scene = deviceScene([device]);
  return { scene, markup: { __html: renderScene(scene) } };
};
const landingArt = stations.map(single);
const chapterArt = guideDevices.map(single);

export function Station({ index, guide = false }: { index: number; guide?: boolean }) {
  const svg = useRef<SVGSVGElement>(null);
  const drawings = guide ? chapterArt : landingArt;
  const drawing = drawings[index] ?? drawings[0]!;
  useEffect(() => {
    if (!svg.current) return;
    const mounted = mountScene(svg.current, drawing.scene);
    return () => mounted.destroy();
  }, [drawing]);
  return (
    <svg
      ref={svg}
      aria-hidden
      className="iso-scene"
      viewBox={`0 0 ${VIEW[0]} ${VIEW[1]}`}
      dangerouslySetInnerHTML={drawing.markup}
    />
  );
}

export function Illustration({
  active,
  onHover,
  onPress,
  children,
  artwork = scene,
}: {
  artwork?: typeof scene;
  active: number;
  onHover?: (step: number | null) => void;
  onPress?: (step: number) => void;
  children?: ReactNode;
}) {
  return (
    <IsoPicture
      scene={artwork}
      active={String(active)}
      onHover={(id) => onHover?.(isStep(id) ? Number(id) : null)}
      onPress={(id) => {
        if (isStep(id)) onPress?.(Number(id));
      }}
    >
      {children}
    </IsoPicture>
  );
}

export function PanelArt({ initial = 1, review }: { initial?: number; review?: ReviewKey | undefined }) {
  const artwork = review ? panelScenes[review] : scene;
  const fa = useLocale() === "fa";
  const [, , , ...steps] = fa ? copy.fa : copy.en;
  const modal = useRef<HTMLDialogElement>(null);
  const launcher = useRef<HTMLButtonElement>(null);
  const description = useId();
  const [step, setStep] = useState(initial);
  const [hover, setHover] = useState<number | null>(null);
  const [focus, setFocus] = useState<number | null>(null);
  const active = hover ?? focus ?? step;
  const name = fa ? "نمای بزرگ روند استخدام" : "Explore hiring steps";
  function arrows(event: KeyboardEvent<HTMLElement>) {
    if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey || event.nativeEvent.isComposing) return;
    if (!modal.current?.open && event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    const forward = fa ? "ArrowLeft" : "ArrowRight";
    const back = fa ? "ArrowRight" : "ArrowLeft";
    const row =
      event.target instanceof HTMLElement && event.target.hasAttribute("data-pin")
        ? "button[data-pin]"
        : "button[aria-pressed]";
    const controls = modal.current?.querySelectorAll<HTMLButtonElement>(row);
    // Tab can put focus on a step other than the selected one.
    const index = controls ? Array.from(controls).findIndex((node) => node === event.target) : -1;
    const start = index >= 0 ? index : step;
    let next: number;
    if (event.key === forward || event.key === "ArrowDown") next = (start + 1) % steps.length;
    else if (event.key === back || event.key === "ArrowUp") next = (start + steps.length - 1) % steps.length;
    else if (event.key === "Home") next = 0;
    else if (event.key === "End") next = steps.length - 1;
    else return;
    event.preventDefault();
    setHover(null);
    setStep(next);
    if (modal.current?.open) controls?.[next]?.focus();
  }
  function bindings(index: number) {
    return {
      "aria-controls": description,
      onFocus: () => {
        setHover(null);
        setFocus(index);
      },
      onBlur: () => setFocus(null),
      onPointerEnter: () => setHover(index),
      onPointerLeave: () => setHover(null),
      onClick: () => setStep(index),
    };
  }
  return (
    <div className={styles.mini}>
      <button
        ref={launcher}
        className={styles.enlarge}
        aria-label={name}
        title={name}
        aria-haspopup="dialog"
        type="button"
        onKeyDown={arrows}
        onPointerLeave={() => setHover(null)}
        onClick={() => {
          setStep(active);
          setHover(null);
          modal.current?.showModal();
        }}
      >
        <Illustration artwork={artwork} active={active} onHover={setHover} />
        <Maximize2 size={15} aria-hidden />
      </button>
      <dialog
        className={styles.zoom}
        ref={modal}
        aria-label={name}
        onKeyDown={arrows}
        onClose={() => {
          setHover(null);
          setFocus(null);
          // Native close can restore focus before the queued close event. Leave
          // the user's next control alone if they have already moved on.
          const current = document.activeElement;
          if (!modal.current?.open && (!current || current === document.body || modal.current?.contains(current))) {
            launcher.current?.focus({ preventScroll: true });
          }
        }}
      >
        <header>
          <strong>{name}</strong>
          <button type="button" aria-label={fa ? "بستن" : "Close"} onClick={() => modal.current?.close()}>
            <X size={20} aria-hidden />
          </button>
        </header>
        <Illustration
          artwork={artwork}
          active={active}
          onHover={setHover}
          onPress={(index) => {
            setFocus(null);
            setStep(index);
          }}
        >
          {steps.map(([label], index) => (
            <button
              key={label}
              type="button"
              className="iso-pin"
              data-pin={index}
              data-near={active === index || undefined}
              aria-current={step === index ? "step" : undefined}
              aria-label={fa ? "نمایش " + label : "Show " + label}
              title={label}
              {...bindings(index)}
            >
              {(index + 1).toLocaleString(fa ? "fa-IR" : "en")}
            </button>
          ))}
        </Illustration>
        <div className={styles.choices}>
          {steps.map(([label], index) => (
            <button key={label} type="button" aria-pressed={step === index} {...bindings(index)}>
              {label}
            </button>
          ))}
        </div>
        <p id={description} aria-live="polite">
          {steps[active]?.[1]}
        </p>
      </dialog>
    </div>
  );
}

export function PanelHeader({
  children,
  initial = 1,
  compact = false,
  review,
  subject,
}: {
  children: ReactNode;
  initial?: 0 | 1 | 2;
  compact?: boolean;
  review?: ReviewKey;
  subject?: string | undefined;
}) {
  return (
    <div className={compact ? [styles.band, styles.compact].join(" ") : styles.band}>
      <div className={styles.actions}>
        {children}
        {review && <PanelReview review={review} subject={subject} />}
      </div>
      <PanelArt key={initial} initial={initial} review={review} />
    </div>
  );
}

type Props = {
  brand: ReactNode;
  controls: ReactNode;
  cta: ReactNode;
  resources: ReactNode;
  locale: string;
  market: string | undefined;
  companionUrls: [string | undefined, string | undefined];
};

export function HiringScene({ brand, controls, cta, resources, locale, market, companionUrls }: Props) {
  const [pinned, setPinned] = useState<number | null>(null);
  const [hover, setHover] = useState<number | null>(null);
  const [focused, setFocused] = useState<number | null>(null);
  const [automatic, setAutomatic] = useState(0);
  const [visible, setVisible] = useState(false);
  const [motion, setMotion] = useState(false);
  const container = useRef<HTMLDivElement>(null);
  const buttons = useRef<(HTMLButtonElement | null)[]>([]);
  const selected = hover ?? focused ?? pinned;
  const active = selected ?? automatic;
  const running = visible && motion && selected === null;

  useEffect(() => {
    const media = window.matchMedia("(prefers-reduced-motion: reduce)");
    const sync = () => setMotion(!media.matches);
    sync();
    media.addEventListener("change", sync);
    const observer = new IntersectionObserver(([entry]) => setVisible(Boolean(entry?.isIntersecting)));
    if (container.current) observer.observe(container.current);
    return () => {
      media.removeEventListener("change", sync);
      observer.disconnect();
    };
  }, []);

  useEffect(() => {
    if (!running) return;
    const timer = window.setInterval(() => setAutomatic((i) => (i + 1) % icons.length), 4500);
    return () => window.clearInterval(timer);
  }, [running]);

  function toggle(index: number) {
    setPinned((current) => (current === index ? null : index));
  }

  function move(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    if (event.ctrlKey || event.metaKey || event.altKey || event.shiftKey || event.nativeEvent.isComposing) return;
    const delta = locale === "fa" ? -1 : 1;
    const destinations: Record<string, number> = {
      Home: 0,
      End: icons.length - 1,
      ArrowDown: index + 1,
      ArrowUp: index - 1,
      ArrowRight: index + delta,
      ArrowLeft: index - delta,
    };
    if (event.key === "Escape") {
      setPinned(null);
      setFocused(null);
      setHover(null);
    }
    const next = destinations[event.key];
    if (next !== undefined) {
      event.preventDefault();
      setHover(null);
      const target = (next + icons.length) % icons.length;
      if (event.currentTarget.hasAttribute("data-pin")) {
        container.current?.querySelector<HTMLButtonElement>(`button[data-pin="${target}"]`)?.focus();
      } else {
        buttons.current[target]?.focus();
      }
    }
  }
  const fa = locale === "fa";
  const story = fa ? stories.fa : stories.en;
  const [heading, body, hint, ...steps] = locale === "fa" ? copy.fa : copy.en;
  return (
    <div className={styles.page}>
      <div className={styles.wrap}>
        <header className={styles.nav}>
          <div className={styles.brand}>{brand}</div>
          <nav className={styles.jump}>
            <details
              className={styles.menu}
              onToggle={({ currentTarget }) => {
                if (currentTarget.open && !currentTarget.querySelector("a:focus")) {
                  currentTarget.querySelector(":scope > div")?.scrollTo?.(0, 0);
                }
              }}
              onKeyDown={navigateResources}
              onBlur={(event) => {
                if (event.relatedTarget && !event.currentTarget.contains(event.relatedTarget))
                  event.currentTarget.open = false;
              }}
            >
              <summary>
                {fa ? "استخدام شیفتی" : "Shift hiring"}
                <ChevronDown size={15} aria-hidden />
              </summary>
              <div>
                <section>
                  <a
                    className={styles.chapterTitle}
                    href={`/reference/index.html?lang=${fa ? "fa" : "en"}&section=handbook`}
                  >
                    {fa ? "راهنمای امکانات" : "Feature guides"}
                    <ArrowUpRight size={16} aria-hidden />
                  </a>
                  {chapters.map((chapter) => (
                    <a
                      key={chapter.id}
                      href={`/reference/index.html?lang=${fa ? "fa" : "en"}&section=handbook&item=${chapter.id}`}
                    >
                      {fa ? chapter.fa : chapter.en}
                    </a>
                  ))}
                </section>
                <section>
                  <strong>{fa ? "جریان کار" : "How it works"}</strong>

                  {steps.map(([label], index) => {
                    const Icon = icons[index] ?? icons[0];
                    return (
                      <a
                        key={label}
                        href={"#feature-" + index}
                        onClick={(event) => {
                          setPinned(index);
                          event.currentTarget.closest("details")?.removeAttribute("open");
                        }}
                      >
                        <Icon size={18} aria-hidden />
                        {label}
                      </a>
                    );
                  })}
                  <a href={`/reference/index.html?lang=${fa ? "fa" : "en"}&section=workflows`}>
                    <ArrowUpRight size={18} aria-hidden />
                    {fa ? "گردش‌های دستیار" : "Copilot workflows"}
                  </a>
                  <a href={`/reference/index.html?lang=${fa ? "fa" : "en"}&section=events`}>
                    <ArrowUpRight size={18} aria-hidden />
                    {fa ? "اتصال‌ها" : "Integrations"}
                  </a>
                  <a href={fa ? "/reference/index.html?lang=fa" : "/reference/index.html?lang=en"}>
                    <Braces size={18} aria-hidden />
                    {fa ? "مستندات توسعه‌دهندگان" : "Developer docs"}
                  </a>
                </section>
              </div>
            </details>
            <a
              className={styles.resourceLink}
              href={`/reference/index.html?lang=${fa ? "fa" : "en"}&section=workflows`}
            >
              {fa ? "کارهای دستیار" : "AI workflows"}
            </a>
            <a className={styles.resourceLink} href={`/reference/index.html?lang=${fa ? "fa" : "en"}&section=events`}>
              {fa ? "اتصال‌ها" : "Integrations"}
            </a>
            <a href={(fa ? "" : "/en") + "/docs"}>{fa ? "راهنما" : "Docs"}</a>
            <a className={styles.howLink} href="#workflow">
              {fa ? "روند کار" : "How it works"}
            </a>
            <a href="#network">{fa ? "محصولات رسانا" : "Resana Hire"}</a>
          </nav>
          <nav className={styles.links}>
            {market && (
              <a className={styles.market} href={market}>
                {locale === "fa" ? "جست‌وجو در بازار کار" : "Explore the job market"}
              </a>
            )}
            {controls}
          </nav>
        </header>
        <div className={styles.hero}>
          <div className={styles.intro}>
            <h1>{heading}</h1>
            <p>{body}</p>
            <div className={styles.cta}>
              {cta}
              <small>{hint}</small>
            </div>
          </div>
          <div>
            <div className={styles.art} data-running={running} ref={container}>
              <Illustration active={active} onHover={setHover} onPress={toggle}>
                {steps.map(([label], index) => (
                  <button
                    key={label}
                    type="button"
                    className="iso-tag"
                    data-pin={index}
                    data-near={active === index}
                    aria-pressed={pinned === index}
                    onFocus={() => setFocused(index)}
                    onBlur={() => setFocused(null)}
                    onKeyDown={(event) => move(event, index)}
                    onPointerEnter={() => setHover(index)}
                    onPointerLeave={() => setHover(null)}
                    onClick={() => toggle(index)}
                  >
                    {label}
                  </button>
                ))}
              </Illustration>
            </div>
            <p className={styles.hint}>
              {locale === "fa"
                ? "برای بررسی هر مرحله، روی تصویر یا عنوان آن بزنید."
                : "Select a part of the illustration or a step below to explore."}
            </p>
          </div>
        </div>
        <div className={styles.steps}>
          {steps.map(([label, desc], index) => {
            const Icon = icons[index] ?? icons[0];
            return (
              <button
                key={label}
                type="button"
                className={styles.step}
                ref={(element) => {
                  buttons.current[index] = element;
                }}
                aria-pressed={pinned === index}
                data-active={active === index}
                onKeyDown={(event) => move(event, index)}
                onPointerEnter={() => setHover(index)}
                onPointerLeave={() => setHover(null)}
                onFocus={() => setFocused(index)}
                onBlur={() => setFocused(null)}
                onClick={() => toggle(index)}
              >
                <Icon aria-hidden />
                <span>
                  <strong>{label}</strong>
                  <small>{desc}</small>
                </span>
              </button>
            );
          })}
        </div>
        <section className={styles.workflow} id="workflow">
          <h2>{story[0]}</h2>
          <article id="feature-0" className={styles.story}>
            <div>
              <h3>{story[1]}</h3>
              <p>{story[2]}</p>
            </div>
            <Station index={0} />
          </article>
          <article id="feature-1" className={styles.story}>
            <div>
              <h3>{story[3]}</h3>
              <p>{story[4]}</p>
            </div>
            <Station index={1} />
          </article>
          <article id="feature-2" className={styles.story}>
            <div>
              <h3>{story[5]}</h3>
              <p>{story[6]}</p>
            </div>
            <Station index={2} />
          </article>
        </section>
        {resources}
        <section className={styles.network} id="network">
          <h2>{fa ? "یک حساب برای محصولات رسانا" : "One account for Resana Hire"}</h2>
          <p>
            {fa
              ? "با همان حساب سازمانی بین ابزارهای فعال تیم جابه‌جا شوید. کادر برای بررسی گروهی رزومه‌ها، فوری برای استخدام شعبه‌ها و نیرو برای استخدام از راه گفت‌وگو طراحی شده‌اند. دسترسی به هر محصول را مدیر سازمان مشخص می‌کند."
              : "Use your organization account to open the tools your team has enabled. Kadr brings interviewers together, Fori coordinates shifts across branches and Niroo guides a small business through a hire. Your organization controls access to each product."}
          </p>
          <nav>
            {companionUrls[0] && (
              <a href={companionUrls[0]}>
                <Inbox aria-hidden />
                {fa ? "کادر" : "Kadr"}
                <ArrowUpRight size={16} aria-hidden />
              </a>
            )}
            {companionUrls[1] && (
              <a href={companionUrls[1]}>
                <Mic aria-hidden />
                {fa ? "نیرو" : "Niroo"}
                <ArrowUpRight size={16} aria-hidden />
              </a>
            )}
            {market && (
              <a href={market}>
                {fa ? "بازار کار" : "Job market"}
                <ArrowUpRight size={16} aria-hidden />
              </a>
            )}
          </nav>
        </section>
        <footer className={styles.closing}>
          <h2>{story[7]}</h2>
          <div className={styles.cta}>{cta}</div>
        </footer>
      </div>
    </div>
  );
}
