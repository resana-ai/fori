import { BookOpen } from "lucide-react";
import { setRequestLocale } from "next-intl/server";
import { ThemeToggle } from "@resana/ui/theme";
import { LocaleSwitcher } from "@resana/ui/locale-switcher";
import GuideArt from "@/components/guide-art";
import { ProductGuide } from "@/components/product-guide";
import styles from "@/components/hiring-scene.module.css";

const content = {
  en: [
    "Fori guide",
    "Sign in with a Resana account and select the right organization. Managers see the branches they have permission to manage. Other hiring products are optional.",
    [
      "Check your branches",
      "Find the location by name or its poster code. Confirm the address and status. If a location is missing, ask your organization administrator to check your assignment.",
      "/branches",
    ],
    [
      "Open a requisition",
      "Choose a role, branches and target staffing levels. Confirm the work hours and compensation before making an opening public.",
      "/requisitions/new",
    ],
    [
      "Review applicants",
      "Check the available shifts and latest note beside Next step. Drafting an offer sends nothing. Review the applicant’s exact message, notice and channels before selecting it. The link and deadline are set on send. Updated terms need a fresh review.",
      "/applications",
    ],
    [
      "Run an interview day",
      "Filter Today by branch, shift or calls due. Shifts follow Tehran time. Prepare call gives a dial link for 60 seconds. Mark a follow-up complete only after reaching the person. This leaves attendance unchanged. Return to the queue to resume where you left off.",
      "/today",
    ],
  ],
  fa: [
    "راهنمای فوری",
    "با حساب رسانا وارد شوید و سازمان درست را انتخاب کنید. مدیران فقط شعبه‌های مجاز را می‌بینند. محصولات دیگر اختیاری‌اند.",
    [
      "بررسی شعبه‌ها",
      "شعبه را با نام یا کد پوستر پیدا کنید. آدرس و وضعیت را بررسی کنید. اگر شعبه‌ای را نمی‌بینید، از مدیر سازمان بخواهید دسترسی شما را بررسی کند.",
      "/branches",
    ],
    [
      "ثبت درخواست نیرو",
      "عنوان شغل، شعبه‌ها و تعداد نیروی مورد نیاز را وارد کنید. ساعت کار و دستمزد را قبل از انتشار بررسی کنید.",
      "/requisitions/new",
    ],
    [
      "بررسی متقاضیان",
      "شیفت‌های آزاد و آخرین یادداشت را کنار «گام بعدی» ببینید. پیش‌نویس، پیامی نمی‌فرستد. پیش از ارسال پیشنهاد، متن پیام، رضایت متقاضی و کانال‌های مجاز را بررسی کنید. پیوند و مهلت پاسخ هنگام ارسال تعیین می‌شوند. تغییر شرایط به تأیید دوباره نیاز دارد.",
      "/applications",
    ],
    [
      "روز مصاحبه",
      "در «امروز»، شعبه، شیفت به وقت تهران یا افراد نیازمند تماس را انتخاب کنید. با «آماده‌سازی تماس» پیوند شماره‌گیری تا ۶۰ ثانیه فعال می‌شود. پس از گفتگو «ثبت پیگیری» را بزنید. وضعیت حضور تغییر نمی‌کند. هنگام بازگشت، جای شما در فهرست حفظ می‌شود.",
      "/today",
    ],
  ],
} as const;

export default async function Guide({ params }: { params: Promise<{ locale: string }> }) {
  const { locale } = await params;
  setRequestLocale(locale);
  const fa = locale === "fa";
  const prefix = fa ? "" : "/en";
  const [title, intro, ...sections] = fa ? content.fa : content.en;
  return (
    <main id="main" className={styles.page}>
      <div className={styles.wrap}>
        <header className={styles.nav}>
          <a href={prefix + "/"} className={styles.brand}>
            <BookOpen aria-hidden />
            {fa ? "فوری" : "Fori"}
          </a>
          <div className="flex items-center gap-1">
            <LocaleSwitcher
              options={[
                { locale: "fa", href: "/docs" },
                { locale: "en", href: "/en/docs" },
              ]}
            />
            <ThemeToggle />
          </div>
        </header>
        <ProductGuide title={title} intro={intro} sections={sections} fa={fa} prefix={prefix} />
        <GuideArt locale={fa ? "fa" : "en"} />
      </div>
    </main>
  );
}
