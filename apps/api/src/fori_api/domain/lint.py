"""Lint of ad texts, custom questions and rule wording (spec §3 "rules and lint", §7, §10).

A versioned dictionary of discriminatory Persian phrasings (gender, age, marital status,
appearance, ethnicity, religion, nationality, military service, health) plus fraud patterns.
Matching runs on a normalised key — Arabic/Persian letter forms, digits, ZWNJ, kashida and
diacritics collapse — so «فقط آقايان»، «فقط آقا‌یان» and «فقـط آقایان» are all found.
``block`` findings stop publishing until the text is rewritten; ``warn`` findings are shown only.
Deterministic: no AI is involved, so linting works when Core's ``ai`` module is down.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

from fori_common.persian import normalize_text

DICTIONARY_VERSION = "lint-1405.1"

type Severity = Literal["block", "warn"]
type Category = Literal[
    "gender",
    "age",
    "marital",
    "appearance",
    "ethnicity",
    "religion",
    "nationality",
    "military",
    "health",
    "experience",
    "photo",
    "money",
]

CATEGORY_LABELS: dict[str, str] = {
    "gender": "جنسیت",
    "age": "سن",
    "marital": "وضعیت تأهل",
    "appearance": "ظاهر، قد یا وزن",
    "ethnicity": "قومیت یا زبان مادری",
    "religion": "دین یا مذهب",
    "nationality": "ملیت",
    "military": "وضعیت نظام وظیفه",
    "health": "سلامت یا معلولیت",
    "experience": "سابقه",
    "photo": "عکس",
    "money": "درخواست پول",
}

SUGGESTIONS: dict[str, str] = {
    "gender": "آگهی را برای همه بنویسید؛ کار را توصیف کنید، نه جنسیت فرد را.",
    "age": "شرط سنی حذف می‌شود؛ حداقل سن قانونی را فوری خودش بررسی می‌کند.",
    "marital": "وضعیت تأهل ربطی به انجام کار ندارد؛ حذفش کنید.",
    "appearance": "به‌جای ظاهر، رفتار حرفه‌ای یا لباس فرم را بنویسید.",
    "ethnicity": "اگر زبان خاصی برای کار لازم است، مهارت گفت‌وگو را بنویسید، نه قومیت.",
    "religion": "دین و مذهب نمی‌تواند شرط استخدام باشد؛ حذفش کنید.",
    "nationality": "به‌جای ملیت، «مجوز قانونی کار» را در مرحله‌ی مدارک بخواهید.",
    "military": (
        "وضعیت نظام وظیفه را نمی‌شود شرط کرد؛ "
        "اگر قانون آن را لازم می‌داند، درخواست بررسی حقوقی بدهید."
    ),
    "health": "به‌جای سلامت کامل، توانایی انجام کار مشخص (مثلاً جابه‌جایی بار) را بنویسید.",
    "experience": "برای کارهای ساده، سابقه را اجباری نکنید تا افراد تازه‌کار هم درخواست بدهند.",
    "photo": "در درخواست عکس نمی‌خواهیم؛ مدارک فقط بعد از تصمیم و از صفحه‌ی امن گرفته می‌شود.",
    "money": "فوری هرگز از متقاضی پول نمی‌خواهد؛ هر هزینه یا واریز را حذف کنید.",
}


@dataclass(frozen=True, slots=True)
class Term:
    category: str
    pattern: re.Pattern[str]
    severity: Severity = "block"


@dataclass(frozen=True, slots=True)
class Finding:
    severity: Severity
    category: str
    field: str
    term: str
    suggestion: str

    def as_dict(self) -> dict[str, str]:
        return {
            "severity": self.severity,
            "category": self.category,
            "field": self.field,
            "term": self.term,
            "suggestion": self.suggestion,
        }


def _t(category: str, pattern: str, severity: Severity = "block") -> Term:
    return Term(category, re.compile(pattern), severity)


_EXPERIENCE_CONTEXT = r"(?<!سابقه )(?<!سابقه کار )(?<!تجربه )(?<!تجربه کاری )"

TERMS: tuple[Term, ...] = (
    # gender
    _t("gender", r"\bفقط (آقا|آقایان|آقایون|خانم|خانم ها|بانوان|مرد|مردان|زن|زنان)\b"),
    _t("gender", r"\b(آقا|آقایان|آقایون|خانم|خانم ها|بانو|بانوان)\b"),
    _t("gender", r"\b(مرد|مردان|زن|زنان|دختر|دختران|پسر|پسران)\b"),
    _t("gender", r"\b(جنسیت|مذکر|مونث)\b"),
    # age (the platform rule handles the legal minimum)
    _t("age", _EXPERIENCE_CONTEXT + r"\b(حداکثر|حداقل|زیر|بالای|کمتر از|بیشتر از)\s*\d{1,2}\s*سال"),
    _t("age", r"\bسن\s*(بین|زیر|بالای|حداکثر|حداقل|تا)\b"),
    _t("age", r"\b(رده|محدوده|بازه) سنی\b"),
    _t("age", r"\b(جوان|جوانان|میانسال|مسن)\b"),
    _t("age", r"\bمتولد(ین)?\s*(سال\s*)?\d{2,4}"),
    # marital status
    _t("marital", r"\b(مجرد|مجردها|متاهل|متاهلین|تاهل)\b"),
    # appearance, height, weight
    _t("appearance", r"\bظاهر\s*(مناسب|خوب|زیبا|موجه|جذاب)\b"),
    _t("appearance", r"\bخوش\s*(چهره|سیما|تیپ|قیافه|اندام|بر و رو)\b"),
    _t("appearance", r"\b(قد بلند|قد\s*(حداقل|بالای)?\s*\d{3}|وزن|اضافه وزن|لاغر|چاق)\b"),
    _t("appearance", r"\bظاهر\s*آراسته\b", "warn"),
    # ethnicity / mother tongue / origin
    _t("ethnicity", r"\b(ترک|کرد|لر|عرب|بلوچ|گیلک|ترکمن|لک)\s*(زبان|تبار|نژاد)\b"),
    _t("ethnicity", r"\b(بلوچ|ترکمن|قومیت|نژاد|بومی|غیربومی)\b"),
    # religion
    _t(
        "religion",
        r"\b(مسلمان|شیعه|سنی|اهل سنت|مسیحی|ارمنی|زرتشتی|یهودی|بهایی|نمازخوان|متدین|مذهبی)\b",
    ),
    _t("religion", r"\b(با حجاب|حجاب کامل|چادری|محجبه)\b"),
    _t("religion", r"\bمتعهد\b", "warn"),
    # nationality
    _t(
        "nationality",
        r"\b(فقط ایرانی|ایرانی الاصل|اتباع|افغانی|افغانستانی|غیرایرانی|تابعیت|ملیت)\b",
    ),
    # military service
    _t(
        "military",
        r"\b(پایان خدمت|کارت پایان خدمت|معافیت|معاف از خدمت|نظام وظیفه|مشمول|مشمولین|سربازی)\b",
    ),
    # health / disability
    _t(
        "health",
        r"\b(سلامت کامل|سلامت جسمی|سلامت جسمانی|سالم بودن|معلول|معلولیت|بیماری خاص|نقص عضو)\b",
    ),
    # photo
    _t("photo", r"\b(عکس پرسنلی|ارسال عکس|همراه عکس|با عکس)\b"),
    # fraud: money from applicants
    _t("money", r"\b(هزینه ثبت نام|واریز|ودیعه|پیش پرداخت|هزینه آموزش|مبلغ ضمانت)\b"),
    # experience as a hard requirement (warning only)
    _t("experience", r"\b(سابقه کار الزامی|سابقه الزامی|حتما سابقه|فقط با سابقه)\b", "warn"),
)

_KASHIDA = re.compile("ـ")
_SPACES = re.compile(r"\s+")
_COMMAS = re.compile(r"\s*([،,])(?:\s*[،,])*")  # what a removed phrase leaves between commas


def lint_key(text: str) -> str:
    """Normalised text the dictionary is written against (Latin digits, ZWNJ as a space)."""
    normal = normalize_text(_KASHIDA.sub("", text))
    return _SPACES.sub(" ", normal.replace("‌", " ").replace("-", " ")).strip().casefold()


def extra_terms(items: Iterable[dict[str, str]]) -> tuple[Term, ...]:
    """Dictionary additions approved by ops (``/v1/ops/lint-dictionary``, two-person rule)."""
    terms = []
    for item in items:
        if item.get("category") in SUGGESTIONS and item.get("pattern"):
            severity: Severity = "warn" if item.get("severity") == "warn" else "block"
            terms.append(Term(item["category"], re.compile(lint_key(item["pattern"])), severity))
    return tuple(terms)


def lint_text(text: str, field: str, extra: tuple[Term, ...] = ()) -> list[Finding]:
    key = lint_key(text)
    findings: list[Finding] = []
    seen: set[tuple[str, str]] = set()
    for term in (*TERMS, *extra):
        for match in term.pattern.finditer(key):
            found = match.group(0).strip()
            if (term.category, found) in seen:
                continue
            seen.add((term.category, found))
            findings.append(
                Finding(term.severity, term.category, field, found, SUGGESTIONS[term.category])
            )
    # an inner phrase ("آقا") already covered by a longer one ("فقط آقا") is not repeated
    return [
        f
        for f in findings
        if not any(
            o is not f and o.category == f.category and f.term in o.term and o.term != f.term
            for o in findings
        )
    ]


def lint_fields(fields: Iterable[tuple[str, str]], extra: tuple[Term, ...] = ()) -> list[Finding]:
    """Lint several ``(field, text)`` pairs, e.g. title, description and custom questions."""
    findings: list[Finding] = []
    for field, text in fields:
        if text:
            findings.extend(lint_text(text, field, extra))
    return findings


def blocking(findings: Iterable[Finding]) -> list[Finding]:
    return [f for f in findings if f.severity == "block"]


def remove_blocked(text: str) -> str:
    """The text with every blocking phrase removed (the "remove by default" action of spec §7)."""
    cleaned = lint_key(text)
    for term in TERMS:
        if term.severity == "block":
            cleaned = term.pattern.sub("", cleaned)
    return _SPACES.sub(" ", _COMMAS.sub(r"\1", cleaned)).strip(" ،,.-")
