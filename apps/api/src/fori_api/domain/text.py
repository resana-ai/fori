"""Deterministic texts: per-branch ad text, the guided-publishing pack and message templates.

The ad text is built only from requisition fields (spec §3 "ad preview"); optional AI polishing is
an add-on whose every number, date and address must match this text. Message templates allow only
declared variables, and the anti-fraud clause and cancel/reschedule links cannot be removed
(spec §3 "templates").
"""

import re
import string
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

from fori_api.domain.display import day_month
from fori_api.domain.pay import Pay
from fori_api.domain.rules import DOCUMENT_TYPES, Rule
from fori_api.domain.shifts import Shift

NO_MONEY = "فوری هرگز از شما پول یا اطلاعات کارت بانکی نمی‌خواهد."
EMPLOYMENT_FA: dict[str, str] = {
    "full_time": "تمام‌وقت",
    "part_time": "پاره‌وقت",
    "seasonal": "فصلی",
    "temporary": "موقت",
}
CHANNEL_FA: dict[str, str] = {
    "resana": "رسانا",
    "own_channel": "کانال بله/تلگرام شرکت",
    "board": "سایت کاریابی",
    "guided_manual": "انتشار دستی (دیوار و سایت‌های کاریابی)",
    "qr": "پوستر QR",
}
# suggested category on Divar-like boards, by role template key
BOARD_CATEGORY: dict[str, str] = {
    "cashier": "استخدام و کاریابی › فروشگاه و رستوران › صندوقدار",
    "sales": "استخدام و کاریابی › فروشگاه و رستوران › فروشنده",
    "shelf_stocker": "استخدام و کاریابی › فروشگاه و رستوران › نیروی فروشگاه",
    "warehouse": "استخدام و کاریابی › حمل‌ونقل و انبار › انباردار",
    "courier": "استخدام و کاریابی › حمل‌ونقل و انبار › پیک",
    "production": "استخدام و کاریابی › صنعتی و فنی › کارگر",
    "call_center": "استخدام و کاریابی › اداری › اپراتور تلفن",
    "guard": "استخدام و کاریابی › خدماتی › نگهبان",
    "service": "استخدام و کاریابی › خدماتی › نیروی خدماتی",
    "cook": "استخدام و کاریابی › فروشگاه و رستوران › آشپز",
    "waiter": "استخدام و کاریابی › فروشگاه و رستوران › گارسون",
}


@dataclass(frozen=True, slots=True)
class AdInput:
    title: str
    company: str
    branch_name: str
    city: str
    district: str
    shifts: Sequence[Shift]
    pay: Pay
    employment_type: str
    documents: Sequence[str]
    rules: Sequence[Rule]
    deadline: date | None
    apply_url: str


def ad_text(ad: AdInput, *, channel: str = "resana") -> str:
    lines = [
        f"استخدام {ad.title} — {ad.company}، شعبه‌ی {ad.branch_name} ({ad.district}، {ad.city})"
    ]
    lines.append(f"نوع همکاری: {EMPLOYMENT_FA.get(ad.employment_type, ad.employment_type)}")
    lines.append(f"دستمزد: {ad.pay.display()}")
    lines.append("شیفت‌ها: " + "، ".join(s.label() for s in ad.shifts))
    if ad.documents:
        names = "، ".join(DOCUMENT_TYPES[d] for d in ad.documents if d in DOCUMENT_TYPES)
        lines.append(f"مدارک لازم بعد از قبول پیشنهاد: {names}")
    rules = [r.candidate_text for r in ad.rules if r.candidate_text]
    if rules:
        lines.append("شرایط این آگهی:")
        lines.extend(f"• {text}" for text in rules)
    if ad.deadline:
        lines.append(f"مهلت: {day_month(ad.deadline)}")
    lines.append("بدون رزومه، در کمتر از ۲ دقیقه درخواست بدهید و همان لحظه وقت مصاحبه بگیرید:")
    lines.append(ad.apply_url)
    lines.append(NO_MONEY)
    return "\n".join(lines)


def guided_pack(
    ad: AdInput, *, role_key: str | None, tracking_code: str, short_link: str
) -> dict[str, Any]:
    """Everything a person needs to post the ad by hand on a board without an official API."""
    title = f"استخدام {ad.title} — {ad.district}"
    return {
        "title": title[:50],
        "body": ad_text(ad, channel="guided_manual").replace(ad.apply_url, short_link),
        "category": BOARD_CATEGORY.get(role_key or "", "استخدام و کاریابی"),
        "tracking_code": tracking_code,
        "short_link": short_link,
        "checklist": [
            "آگهی را از حساب خود شرکت ثبت کنید.",
            f"محله را «{ad.district}» انتخاب کنید.",
            "متن را بدون تغییر عددها و آدرس کپی کنید.",
            "بعد از انتشار، «منتشر کردم» را بزنید و لینک آگهی را وارد کنید.",
        ],
    }


# --- message templates --------------------------------------------------------------------------

TEMPLATES: dict[str, str] = {
    "ack": "{sender}: درخواست شما برای «{title}» ثبت شد. پیگیری: {portal_url}\n" + NO_MONEY,
    "booked": (
        "{sender}: وقت شما {when} در {branch}. مسیر: {map_url} کد حضور: {code}. "
        "تأیید، جابه‌جایی یا لغو: {confirm_url}\n" + NO_MONEY
    ),
    "confirm_24h": "{sender}: {when} در {branch} می‌آیید؟ جواب با یک لمس: {confirm_url}",
    "reminder_2h": "{sender}: یادآوری وقت امروز {when} در {branch}. مسیر: {map_url}",
    "waitlist_offer": (
        "{sender}: یک جا {when} در {branch} خالی شد. "
        "تا ۳۰ دقیقه برایتان نگه می‌داریم: {waitlist_url}"
    ),
    "slot_cancelled": (
        "{sender}: وقت {when} در {branch} لغو شد ({reason}). "
        "برای وقت جدید در اولویت هستید: {portal_url}"
    ),
    "no_show": "{sender}: نرسیدید؟ یک بار می‌توانید وقت جدید بگیرید: {portal_url}",
    "doc_request": (
        "{sender}: برای ادامه این مدارک را تا {due} بفرستید: {docs}. "
        "مدارک را فقط در همین صفحه بفرستید: {documents_url}"
    ),
    "offer": (
        "{sender}: پیشنهاد کار {role} در {branch}، {shift}، {pay}، شروع {start}. "
        "جواب تا {deadline}: {offer_url}\n" + NO_MONEY
    ),
    "offer_reminder": "{sender}: تا {deadline} برای جواب به پیشنهاد کار وقت دارید: {offer_url}",
    "outcome": (
        "{sender}: ممنون از وقتی که گذاشتید؛ این بار نشد. "
        "اگر بخواهید یک نفر دوباره بررسی می‌کند. خبر آگهی‌های بعدی: {portal_url}"
    ),
    "apply_link": "{sender}: لینک درخواست «{title}» در {branch}: {apply_url}\n" + NO_MONEY,
    "portal_link": "{sender}: لینک پیگیری درخواست‌های شما: {portal_url}",
    "review_answer": "{sender}: جواب بررسی دوباره‌ی شما: {answer} {portal_url}",
    "inbox_reply": "{sender}: {body}",
    "data_request": "{sender}: درخواست شما درباره‌ی اطلاعاتتان انجام شد. {detail}",
    "waitlist_left": (
        "{sender}: چون به ۳ پیشنهاد جای خالی جواب ندادید، از فهرست انتظار {branch} خارج شدید. "
        "برای وقت جدید: {portal_url}"
    ),
    "move_offer": (
        "{sender}: شعبه‌ی {branch} پیشنهاد می‌کند وقتتان به {when} جابه‌جا شود. "
        "فقط با تأیید خودتان انجام می‌شود: {portal_url}"
    ),
    "transfer_offer": (
        "{sender}: پیشنهاد انتقال درخواستتان به {branch}. فقط با تأیید خودتان: {portal_url}"
    ),
    "walk_in": (
        "{sender}: حضورتان در {branch} ثبت شد. برای ادامه‌ی درخواست «{title}» این لینک را باز کنید: "
        "{apply_url}\n" + NO_MONEY
    ),
    "continue_apply": "{sender}: درخواست «{title}» را از همین‌جا ادامه بدهید: {apply_url}",
    "offer_withdrawn": (
        "{sender}: پیشنهاد کار {role} در {branch} پس گرفته شد. ممنون از وقتی که گذاشتید. "
        "{portal_url}"
    ),
    "invite_to_book": "{sender}: هنوز وقت مصاحبه نگرفته‌اید. وقت‌های خالی {branch}: {portal_url}",
    "pool_renewal": (
        "{sender}: «خبرم کن» تا {until} فعال است. برای تمدید یا لغو با یک لمس: {portal_url}"
    ),
    "replacement": (
        "{sender}: یک جای {role} در {branch} خالی شد: {shift}، شروع {start}. "
        "می‌آیید؟ جواب تا {deadline}: {replace_url}\n" + NO_MONEY
    ),
}
MANDATORY: dict[str, tuple[str, ...]] = {
    "booked": ("{confirm_url}", NO_MONEY),
    "offer": ("{offer_url}", NO_MONEY),
    "ack": ("{portal_url}", NO_MONEY),
    "apply_link": ("{apply_url}", NO_MONEY),
    "confirm_24h": ("{confirm_url}",),
    "waitlist_offer": ("{waitlist_url}",),
    "doc_request": ("{documents_url}",),
    "walk_in": ("{apply_url}", NO_MONEY),
    "replacement": ("{replace_url}", NO_MONEY),
}


class TemplateError(ValueError):
    pass


def template_variables(body: str) -> set[str]:
    return {name for _, name, _, _ in string.Formatter().parse(body) if name}


def validate_template(kind: str, body: str) -> None:
    """Custom templates may use only the default's variables and keep the mandatory parts."""
    if kind not in TEMPLATES:
        raise TemplateError(f"unknown template {kind!r}")
    extra = template_variables(body) - template_variables(TEMPLATES[kind])
    if extra:
        raise TemplateError(f"variables not allowed: {', '.join(sorted(extra))}")
    for part in MANDATORY.get(kind, ()):
        if part not in body:
            raise TemplateError(f"the template must keep: {part}")


_SPACES = re.compile(r"[ \t]+")


def render(kind: str, variables: Mapping[str, object], override: str | None = None) -> str:
    body = override or TEMPLATES[kind]
    missing = template_variables(body) - set(variables)
    if missing:
        raise TemplateError(f"missing variables: {', '.join(sorted(missing))}")
    return _SPACES.sub(" ", body.format(**variables)).strip()


_WEB_LINK = re.compile(r"https?://[^\s]+", re.IGNORECASE)
_NUMBER = re.compile(r"[0-9۰-۹][0-9۰-۹٬,./:]*")


def _numbers(text: str) -> list[str]:
    from fori_common.persian import to_latin_digits

    return sorted(to_latin_digits(m.group(0)).strip(".,/:") for m in _NUMBER.finditer(text))


def polish_matches(source: str, polished: str, required: Sequence[str]) -> bool:
    """AI polishing may reword, never change facts (spec §3 "ad preview", §7 eval).

    Every number, date and amount of the deterministic text must appear unchanged and no new
    number may appear; the address words, the link and the anti-fraud clause must stay.
    """
    if not polished.strip():
        return False
    if _WEB_LINK.findall(source) != _WEB_LINK.findall(polished):
        return False
    if _numbers(source) != _numbers(polished):
        return False
    return all(part in polished for part in required if part)
