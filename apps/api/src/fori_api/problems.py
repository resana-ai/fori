"""Fori's RFC 9457 problem types (spec §6 "error codes") with fa/en titles.

``type`` is ``https://fori.resana.ai/problems/<slug>``; ``code`` is the slug with underscores.
Titles are short and plain for applicants on a phone; ``detail`` carries the specific reason.
"""

from typing import Any

from fori_api.errors import Problem
from fori_api.i18n import register_titles

TITLES: dict[str, dict[str, str]] = {
    "slot-full": {"fa": "این وقت پر شد", "en": "This slot is full"},
    "hold-expired": {"fa": "مهلت نگه داشتن این جا تمام شد", "en": "The hold has expired"},
    "active-booking-exists": {
        "fa": "الان یک وقت رزروشده دارید",
        "en": "An active booking already exists",
    },
    "reschedule-limit-reached": {
        "fa": "دیگر نمی‌توانید وقت را جابه‌جا کنید",
        "en": "Reschedule limit or cut-off reached",
    },
    "not-eligible": {
        "fa": "برای این شعبه شرایط آگهی را ندارید",
        "en": "Not eligible for this branch",
    },
    "under-legal-age": {
        "fa": "حداقل سن قانونی کار ۱۵ سال تمام است",
        "en": "Below the legal minimum working age",
    },
    "rule-not-allowed": {
        "fa": "این شرط را نمی‌شود در آگهی گذاشت",
        "en": "Rule or ordering key not allowed",
    },
    "discriminatory-term": {
        "fa": "متن آگهی عبارت تبعیض‌آمیز دارد",
        "en": "The ad contains a discriminatory term",
    },
    "human-action-required": {
        "fa": "این کار را فقط یک انسان می‌تواند انجام بدهد",
        "en": "A person must do this",
    },
    "branch-scope-denied": {"fa": "این مورد در شعبه‌های شما نیست", "en": "Outside your branches"},
    "documents-not-allowed": {
        "fa": "الان نمی‌شود این مدارک را خواست",
        "en": "Documents cannot be requested now",
    },
    "headcount-below-filled": {
        "fa": "تعداد نفر شعبه نمی‌تواند از استخدام‌شده‌ها کمتر باشد",
        "en": "Headcount below the filled count",
    },
    "no-free-seat": {"fa": "این شعبه جای خالی ندارد", "en": "This branch has no free seat"},
    "seat-taken": {"fa": "این جا دیگر خالی نیست", "en": "This seat is not free any more"},
    "interview-first": {
        "fa": "با این فرد هنوز مصاحبه نشده است",
        "en": "This person was not interviewed yet",
    },
    "list-changed": {
        "fa": "از وقتی فهرست را دیدید عوض شده است؛ دوباره نگاهش کنید",
        "en": "The list changed since it was reviewed",
    },
    "invalid-transition": {
        "fa": "این کار در وضعیت فعلی ممکن نیست",
        "en": "Not allowed in the current status",
    },
    "opening-closed": {"fa": "این آگهی فعلاً بسته است", "en": "This opening is closed"},
    "otp-invalid": {"fa": "کد تأیید درست نیست یا مهلتش تمام شده", "en": "Invalid or expired code"},
    "otp-rate-limited": {
        "fa": "تعداد درخواست کد زیاد است؛ کمی بعد دوباره امتحان کنید",
        "en": "Too many code requests",
    },
    "already-applied": {
        "fa": "برای این آگهی قبلاً درخواست داده‌اید",
        "en": "Already applied to this requisition",
    },
    "pay-below-minimum": {
        "fa": "دستمزد از حداقل قانونی کمتر است",
        "en": "Pay is below the legal minimum",
    },
    "pay-not-confirmed": {
        "fa": "دستمزد این درخواست نیرو باید دوباره تأیید شود",
        "en": "Pay must be confirmed again",
    },
    "lint-blocked": {
        "fa": "متن آگهی هنوز یک مشکل دارد؛ تا اصلاح نشود منتشر نمی‌شود",
        "en": "Blocking lint findings remain",
    },
    "code-locked": {
        "fa": "بعد از چاپ پوستر نمی‌شود کد شعبه را عوض کرد",
        "en": "Branch code is locked after the first poster",
    },
    "branch-in-use": {
        "fa": "این شعبه آگهی باز یا وقت آینده دارد",
        "en": "Branch has open openings or future slots",
    },
    "capacity-below-booked": {
        "fa": "ظرفیت نمی‌تواند از وقت‌های رزروشده کمتر باشد",
        "en": "Capacity below confirmed bookings",
    },
    "token-invalid": {
        "fa": "این لینک درست نیست یا مهلتش تمام شده",
        "en": "Invalid or expired link",
    },
    "device-verification-required": {
        "fa": "برای امنیت، باید موبایل را با کد تأیید کنید",
        "en": "Verify this device with an SMS code",
    },
    "step-up-required": {
        "fa": "برای ارسال بیش از ۲۰ پیشنهاد، باید کد تأیید بگیرید",
        "en": "Step-up verification required",
    },
    "undo-window-passed": {
        "fa": "دیگر نمی‌شود این کار را برگرداند",
        "en": "The undo window has passed",
    },
    "template-invalid": {"fa": "متن آماده‌ی پیام مشکل دارد", "en": "Invalid message template"},
    "not-iranian-mobile": {
        "fa": "فعلاً فقط شماره‌ی موبایل ایران پذیرفته می‌شود",
        "en": "Only Iranian mobile numbers are accepted",
    },
    "offer-contact-unavailable": {
        "fa": "رضایت و راه‌های تماس با متقاضی را پیش از ارسال بررسی کنید",
        "en": "Check contact permission before sending",
    },
    "offer-policy-denied": {
        "fa": "در سازمان شما پیشنهاد کار را ستاد می‌فرستد",
        "en": "Offer sending is HQ-only in this organisation",
    },
    "export-limit": {
        "fa": "در این ساعت زیاد خروجی گرفته‌اید؛ کمی بعد دوباره امتحان کنید",
        "en": "Export limit reached",
    },
    "two-person-rule": {
        "fa": "این تغییر را باید یک نفر دیگر هم تأیید کند",
        "en": "A second person must approve",
    },
    "integration-unavailable": {
        "fa": "این اتصال برای سازمان فعال نیست",
        "en": "Integration not enabled",
    },
    "reminder-too-soon": {
        "fa": "هر ۲۴ ساعت فقط یک یادآوری می‌شود فرستاد",
        "en": "Manual reminder at most once per 24 hours",
    },
    "already-fixed": {"fa": "پاسخ‌ها را یک بار اصلاح کرده‌اید", "en": "Answers already fixed"},
    "send-link-limit": {
        "fa": "برای امروز یا برای این شماره، بیشتر از این نمی‌شود لینک پیامک کرد",
        "en": "Send-link limit reached",
    },
    "undeliverable": {
        "fa": "این فرد شماره یا ایمیل تأییدشده ندارد",
        "en": "No verified phone or e-mail to send to",
    },
    "consent-required": {
        "fa": "متقاضی به این کار رضایت نداده است",
        "en": "The person has not given consent",
    },
    "action-expired": {
        "fa": "مهلت تصمیم تمام شد؛ دوباره از دستیار بخواهید",
        "en": "Nobody decided in time; ask the agent again",
    },
    "pending-approval": {
        "fa": "این کار منتظر تأیید یک نفر است",
        "en": "Waiting for a person's approval",
    },
}
register_titles(TITLES)


def not_found(what: str = "Not found") -> Problem:
    return Problem(404, "not-found", what)


def invalid_transition(current: str, target: str, **extra: Any) -> Problem:
    return Problem(
        409,
        "invalid-transition",
        "Not allowed in the current status",
        f"{current} → {target}",
        current=current,
        target=target,
        **extra,
    )


def human_required() -> Problem:
    return Problem(403, "human-action-required", "A person must do this", requires_human=True)
