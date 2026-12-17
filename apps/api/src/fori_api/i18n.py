"""fa/en text for problem titles (RFC 9457). ``type`` and ``code`` are never translated."""

from collections.abc import Mapping

from fastapi import Request

TITLES: dict[str, dict[str, str]] = {
    "unauthenticated": {"fa": "اول وارد شوید", "en": "Authentication required"},
    "invalid-token": {
        "fa": "مهلت ورودتان تمام شده؛ دوباره وارد شوید",
        "en": "Invalid or expired token",
    },
    "insufficient-scope": {"fa": "این برنامه اجازه‌ی این کار را ندارد", "en": "Missing scope"},
    "org-required": {"fa": "اول سازمان را انتخاب کنید", "en": "Organization header required"},
    "forbidden": {"fa": "اجازه‌ی این کار را ندارید", "en": "Not allowed"},
    "human-only": {
        "fa": "این کار را فقط خودتان می‌توانید انجام بدهید",
        "en": "Only a person can do this",
    },
    "not-found": {"fa": "پیدا نشد", "en": "Not found"},
    "org-closed": {"fa": "این سازمان بسته شده است", "en": "The organisation was closed"},
    "opening-paused": {"fa": "این آگهی فعلاً متوقف است", "en": "This opening is paused"},
    "not-installed": {
        "fa": "فوری برای این سازمان در رسانا نصب نشده است",
        "en": "Fori is not installed for this organisation",
    },
    "validation-error": {"fa": "اطلاعات درست وارد نشده است", "en": "Invalid input"},
    "version-conflict": {
        "fa": "یک نفر دیگر این مورد را عوض کرده است؛ صفحه را دوباره باز کنید",
        "en": "Resource changed",
    },
    "precondition-required": {
        "fa": "نسخه‌ی مورد (If-Match) لازم است",
        "en": "If-Match header required",
    },
    "idempotency-key-reused": {
        "fa": "این کلید قبلاً با درخواست دیگری استفاده شده است",
        "en": "Idempotency-Key reused",
    },
    "idempotency-in-progress": {
        "fa": "درخواست قبلی هنوز در حال انجام است",
        "en": "Request still in progress",
    },
    "plan-limit-reached": {"fa": "به سقف پلن رسیده‌اید", "en": "Plan limit reached"},
    "rate-limited": {
        "fa": "درخواست‌ها زیاد بود؛ کمی بعد دوباره امتحان کنید",
        "en": "Too many requests",
    },
    "conflict": {
        "fa": "در وضعیت فعلی نمی‌شود این کار را انجام داد",
        "en": "Conflict with the current state",
    },
    "upstream-unavailable": {
        "fa": "رسانا الان در دسترس نیست؛ کمی بعد امتحان کنید",
        "en": "Resana Core is unavailable",
    },
}


def register_titles(titles: Mapping[str, Mapping[str, str]]) -> None:
    """Products add their own problem slugs (e.g. ``duplicate-referral``) at import time."""
    for slug, by_lang in titles.items():
        TITLES[slug] = dict(by_lang)


def request_language(request: Request) -> str:
    header = request.headers.get("accept-language", "fa").lower()
    return "en" if header.startswith("en") else "fa"


def title_for(slug: str, language: str, fallback: str) -> str:
    return TITLES.get(slug, {}).get(language, fallback)
