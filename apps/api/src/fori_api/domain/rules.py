"""Transparent eligibility rules — the ``fori-screening`` engine (spec §2 s2, §3 "rules", §5).

Deterministic and declared: only the rule types and ordering keys below exist, every rule has a
plain-Persian ``candidate_text`` shown on the public ad, and evaluation returns, per chosen branch,
``eligible`` / ``not_eligible`` / ``unknown`` with the exact reason. Nothing here ever produces a
rejection: "not eligible" leads to fixing an answer, a waitlist or a human review (spec §10).
No model, no score, no sensitive attribute (gender, age beyond the legal band, marital status,
religion, ethnicity, nationality, appearance, military service) can be a rule or an ordering key.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Literal

from fori_api.domain.display import day_month, fa
from fori_api.domain.shifts import Shift
from fori_common.jalali import to_jalali

type RuleType = Literal[
    "branch_choice",
    "shift_coverage",
    "start_by",
    "legal_min_age",
    "young_worker_limits",
    "document_declared",
    "experience_declared",
    "custom_yes_no",
]
type OrderingKey = Literal["applied_at", "branch_preference", "shift_overlap", "earliest_start"]
type Verdict = Literal["eligible", "not_eligible", "unknown"]

RULE_TYPES: tuple[str, ...] = (
    "branch_choice",
    "shift_coverage",
    "start_by",
    "legal_min_age",
    "young_worker_limits",
    "document_declared",
    "experience_declared",
    "custom_yes_no",
)
PLATFORM_RULES: tuple[str, ...] = ("legal_min_age", "young_worker_limits")
ORDERING_KEYS: tuple[str, ...] = (
    "applied_at",
    "branch_preference",
    "shift_overlap",
    "earliest_start",
)
MAX_CUSTOM_YES_NO = 2

DOCUMENT_TYPES: dict[str, str] = {
    "national_id_card": "کارت ملی",
    "health_card": "کارت بهداشت",
    "no_criminal_record": "گواهی عدم سوءپیشینه",
    "education_certificate": "مدرک تحصیلی",
    "insurance_record": "سوابق بیمه",
    "work_permit": "مجوز قانونی کار",
}
EXPERIENCE_BANDS: tuple[str, ...] = ("none", "under_1y", "1_3y", "over_3y")
EXPERIENCE_LABELS: dict[str, str] = {
    "none": "بدون سابقه",
    "under_1y": "کمتر از ۱ سال",
    "1_3y": "۱ تا ۳ سال",
    "over_3y": "بیشتر از ۳ سال",
}
DECLARATIONS: tuple[str, ...] = ("have", "getting", "no")
ALL_ELIGIBLE_TEXT = "همه‌ی شرایط این آگهی را دارید."
DOCUMENT_NAMES_EN = {
    "national_id_card": "national ID card",
    "health_card": "health card",
    "no_criminal_record": "criminal record clearance",
    "education_certificate": "education certificate",
    "insurance_record": "insurance record",
    "work_permit": "work permit",
}
EXPERIENCE_EN = {
    "under_1y": "some experience in this role",
    "1_3y": "at least one year of experience in this role",
    "over_3y": "more than three years of experience in this role",
}


class RuleError(ValueError):
    """A rule set that is not allowed (``rule-not-allowed``)."""

    def __init__(self, message: str, *, index: int | None = None) -> None:
        super().__init__(message)
        self.index = index


@dataclass(frozen=True, slots=True)
class Rule:
    type: str
    params: Mapping[str, Any] = field(default_factory=dict)
    branch_ids: tuple[str, ...] | None = None  # None = every branch of the requisition
    candidate_text: str = ""

    def applies_to(self, branch_id: str) -> bool:
        return self.branch_ids is None or branch_id in self.branch_ids


@dataclass(frozen=True, slots=True)
class BranchVerdict:
    branch_id: str
    result: Verdict
    candidate_text: str
    rule_type: str | None = None


@dataclass(frozen=True, slots=True)
class Evaluation:
    verdicts: tuple[BranchVerdict, ...]
    order_key: str

    @property
    def status(self) -> Literal["eligible", "not_eligible", "needs_review"]:
        results = {v.result for v in self.verdicts}
        if "eligible" in results:
            return "eligible"
        if "unknown" in results:
            return "needs_review"
        return "not_eligible"

    @property
    def eligible_branch_ids(self) -> list[str]:
        return [v.branch_id for v in self.verdicts if v.result == "eligible"]


@dataclass(frozen=True, slots=True)
class Answers:
    """The structured answers of one application; free text never feeds a rule."""

    branch_prefs: tuple[str, ...]
    shift_availability: tuple[str, ...]
    values: Mapping[str, Any]
    applied_at: datetime

    def get(self, question_id: str) -> Any:
        return self.values.get(question_id)


# --- validation ---------------------------------------------------------------------------------


def _int(params: Mapping[str, Any], key: str, low: int, high: int, index: int) -> int:
    value = params.get(key)
    if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
        raise RuleError(f"{key} must be an integer between {low} and {high}", index=index)
    return value


def _date(params: Mapping[str, Any], key: str, index: int, *, required: bool) -> date | None:
    value = params.get(key)
    if value is None and not required:
        return None
    try:
        return value if isinstance(value, date) else date.fromisoformat(str(value))
    except ValueError as exc:
        raise RuleError(f"{key} must be an ISO date", index=index) from exc


def normalize_rules(raw: Iterable[Mapping[str, Any]]) -> list[Rule]:
    """Validate a submitted rule list and add the platform rules, which cannot be removed."""
    rules: list[Rule] = []
    custom = 0
    for index, item in enumerate(raw):
        kind = item.get("type")
        if kind not in RULE_TYPES:
            raise RuleError(f"rule type {kind!r} is not allowed", index=index)
        params: dict[str, Any] = dict(item.get("params") or {})
        branch_ids = item.get("branch_ids")
        scope = tuple(str(b) for b in branch_ids) if branch_ids else None
        if kind in PLATFORM_RULES:
            continue  # always added below with fixed parameters
        if kind == "branch_choice":
            params = {
                "max_choices": _int(params or {"max_choices": 3}, "max_choices", 1, 10, index)
            }
        elif kind == "shift_coverage":
            until = _date(params, "until", index, required=False)
            params = {"min_per_week": _int(params, "min_per_week", 1, 7, index)}
            if until:
                params["until"] = until.isoformat()
        elif kind == "start_by":
            start_by = _date(params, "date", index, required=True)
            params = {"date": start_by.isoformat() if start_by else ""}
        elif kind == "document_declared":
            doc = params.get("doc_type")
            if doc not in DOCUMENT_TYPES:
                raise RuleError("doc_type must be one of the declared document types", index=index)
            params = {"doc_type": doc, "accept_getting": bool(params.get("accept_getting", True))}
        elif kind == "experience_declared":
            band = params.get("min_band")
            if band not in EXPERIENCE_BANDS[1:]:
                raise RuleError("min_band must be under_1y, 1_3y or over_3y", index=index)
            params = {"min_band": band}
        elif kind == "custom_yes_no":
            custom += 1
            if custom > MAX_CUSTOM_YES_NO:
                raise RuleError("at most two custom yes/no questions", index=index)
            question = str(params.get("question", "")).strip()
            if not 3 <= len(question) <= 120:
                raise RuleError("question must be 3 to 120 characters", index=index)
            required = params.get("required", "yes")
            if required not in ("yes", "no"):
                raise RuleError("required must be yes or no", index=index)
            params = {"question": question, "required": required, "key": f"custom:{custom}"}
        rule = Rule(type=str(kind), params=params, branch_ids=scope)
        text = str(item.get("candidate_text") or "").strip()
        rules.append(Rule(rule.type, rule.params, rule.branch_ids, text or rule_text(rule)))
    if not any(r.type == "branch_choice" for r in rules):
        base = Rule("branch_choice", {"max_choices": 3})
        rules.insert(0, Rule(base.type, base.params, None, rule_text(base)))
    for kind in PLATFORM_RULES:
        platform_rule = Rule(kind, {})
        rules.append(Rule(kind, {}, None, rule_text(platform_rule)))
    return rules


def normalize_ordering(raw: Sequence[str] | None) -> list[str]:
    keys = list(raw or ["applied_at"])
    for key in keys:
        if key not in ORDERING_KEYS:
            raise RuleError(f"ordering key {key!r} is not allowed")
    if len(set(keys)) != len(keys):
        raise RuleError("ordering keys must be unique")
    if "applied_at" not in keys:
        keys.append("applied_at")  # FIFO always breaks ties
    return keys


# --- texts shown on the public ad ---------------------------------------------------------------


def rule_text(rule: Rule) -> str:
    """The plain-Persian statement of a rule, as it appears under "rules of this ad"."""
    p = rule.params
    match rule.type:
        case "branch_choice":
            return f"می‌توانید تا {fa(p.get('max_choices', 3))} شعبه را انتخاب کنید."
        case "shift_coverage":
            until = f" تا {day_month(date.fromisoformat(p['until']))}" if p.get("until") else ""
            return f"حداقل {fa(p['min_per_week'])} شیفت در هفته{until}."
        case "start_by":
            return f"شروع کار حداکثر تا {day_month(date.fromisoformat(p['date']))}."
        case "legal_min_age":
            return "حداقل سن قانونی کار (۱۵ سال تمام)."
        case "young_worker_limits":
            return "زیر ۱۸ سال: فقط شیفت‌های بدون ساعت شب (۲۲ تا ۶) و بدون کار سخت."
        case "document_declared":
            name = DOCUMENT_TYPES[p["doc_type"]]
            suffix = " (یا در حال گرفتن آن)" if p.get("accept_getting", True) else ""
            return f"داشتن {name}{suffix}."
        case "experience_declared":
            return f"سابقه‌ی همین کار: {EXPERIENCE_LABELS[p['min_band']]} یا بیشتر."
        case "custom_yes_no":
            answer = "بله" if p.get("required", "yes") == "yes" else "خیر"
            return f"{p['question']} (جواب لازم: {answer})"
    raise RuleError(f"unknown rule type {rule.type!r}")  # pragma: no cover - guarded above


def _weekly_requirement(params: Mapping[str, Any]) -> str:
    count = params["min_per_week"]
    label = "shift" if count == 1 else "shifts"
    text = f"at least {count} {label} a week"
    if params.get("until"):
        text += " through " + to_jalali(date.fromisoformat(params["until"])).format("en")
    return text


def english_rule_text(rule: Rule) -> str:
    """Only translate the generated default. Preserve the employer's own wording."""
    if rule.type not in RULE_TYPES or rule.candidate_text != rule_text(rule):
        return rule.candidate_text
    p = rule.params
    match rule.type:
        case "branch_choice":
            count = p.get("max_choices", 3)
            return f"Choose up to {count} {'branch' if count == 1 else 'branches'}."
        case "shift_coverage":
            return f"You must be available for {_weekly_requirement(p)}."
        case "start_by":
            return f"Start by {to_jalali(date.fromisoformat(p['date'])).format('en')}."
        case "legal_min_age":
            return "You must be at least 15 to work."
        case "young_worker_limits":
            return "Under 18s cannot do heavy work or work between 22:00 and 06:00."
        case "document_declared":
            action = "have or be getting" if p.get("accept_getting", True) else "have"
            return f"You must {action} your {DOCUMENT_NAMES_EN[p['doc_type']]}."
        case "experience_declared":
            return f"You need {EXPERIENCE_EN[p['min_band']]}."
        case "custom_yes_no":
            answer = "Yes" if p.get("required", "yes") == "yes" else "No"
            return f"{p['question']} The required answer is {answer}."
    return rule.candidate_text


# --- evaluation ---------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Reason:
    fa: str
    en: str


_NO_MATCH = _Reason(
    "هیچ‌کدام از شیفت‌های انتخابی شما در این آگهی نیست.",
    "None of your selected shifts are available for this job.",
)
_AGE_UNKNOWN = _Reason(
    "بازه‌ی سنی شما مشخص نیست؛ لطفاً به این سؤال پاسخ دهید.",
    "Your age group is missing. Please answer the age question.",
)
_NIGHT_HOURS = _Reason(
    "شیفت‌های انتخابی شما ساعت شب (۲۲ تا ۶) دارند و برای زیر ۱۸ سال مجاز نیستند.",
    "Your selected shifts include hours between 22:00 and 06:00. Under 18s cannot work then.",
)
_COUNT_UNKNOWN = _Reason(
    "تعداد شیفت‌هایی که در هفته می‌توانید بیایید مشخص نیست.",
    "We need to know how many shifts you can work each week.",
)
_START_UNKNOWN = _Reason(
    "زودترین تاریخ شروع کار شما مشخص نیست.",
    "We need to know the earliest date you can start.",
)
_EXPERIENCE_UNKNOWN = _Reason(
    "سابقه‌ی شما در این کار مشخص نیست.",
    "We need to know how much experience you have in this role.",
)


def _coverage_reason(p: Mapping[str, Any], count: int) -> _Reason:
    until = f" تا {day_month(date.fromisoformat(p['until']))}" if p.get("until") else ""
    return _Reason(
        f"این شعبه{until} حداقل {fa(p['min_per_week'])} شیفت در هفته لازم دارد؛ "
        f"شما {fa(count)} شیفت انتخاب کرده‌اید.",
        f"This branch needs {_weekly_requirement(p)}. You selected {count}.",
    )


def _start_reason(deadline: date, start: date) -> _Reason:
    return _Reason(
        f"شروع کار باید حداکثر تا {day_month(deadline)} باشد؛ "
        f"شما از {day_month(start)} می‌توانید شروع کنید.",
        f"You need to start by {to_jalali(deadline).format('en')}. "
        f"Your earliest start date is {to_jalali(start).format('en')}.",
    )


def _document_reason(kind: str, *, unknown: bool) -> _Reason:
    if unknown:
        return _Reason(
            f"معلوم نیست {DOCUMENT_TYPES[kind]} دارید یا نه.",
            f"We need to know whether you have your {DOCUMENT_NAMES_EN[kind]}.",
        )
    return _Reason(
        f"این آگهی {DOCUMENT_TYPES[kind]} لازم دارد.",
        f"This job requires your {DOCUMENT_NAMES_EN[kind]}.",
    )


def _experience_reason(band: str) -> _Reason:
    return _Reason(
        f"این آگهی سابقه‌ی {EXPERIENCE_LABELS[band]} یا بیشتر در همین کار لازم دارد.",
        f"This job requires {EXPERIENCE_EN[band]}.",
    )


def _question_reason(question: str, *, unknown: bool) -> _Reason:
    if unknown:
        return _Reason(
            f"به سؤال «{question}» پاسخ نداده‌اید.",
            f"You haven’t answered “{question}”.",
        )
    return _Reason(
        f"جواب شما به «{question}» با شرط آگهی جور نیست.",
        f"Your answer to “{question}” does not meet the requirement for this job.",
    )


def _possible_reasons(rule: Rule, values: Mapping[str, Any], result: str) -> Iterable[_Reason]:
    """Render the available messages without re-evaluating any conditions or thresholds."""
    p = rule.params
    match rule.type, result:
        case "legal_min_age", "unknown":
            yield _AGE_UNKNOWN
        case "young_worker_limits", "not_eligible":
            yield _NIGHT_HOURS
        case "shift_coverage", "unknown":
            yield _COUNT_UNKNOWN
        case "shift_coverage", "not_eligible":
            yield _NO_MATCH
            count = values.get("shift_coverage")
            if isinstance(count, int) and not isinstance(count, bool):
                yield _coverage_reason(p, count)
        case "start_by", "unknown":
            yield _START_UNKNOWN
        case "start_by", "not_eligible":
            if start := values.get("earliest_start"):
                yield _start_reason(date.fromisoformat(p["date"]), date.fromisoformat(str(start)))
        case "document_declared", _:
            yield _document_reason(p["doc_type"], unknown=result == "unknown")
        case "experience_declared", "unknown":
            yield _EXPERIENCE_UNKNOWN
        case "experience_declared", "not_eligible":
            yield _experience_reason(p["min_band"])
        case "custom_yes_no", _:
            yield _question_reason(p["question"], unknown=result == "unknown")


def english_verdict(
    verdict: dict[str, Any], rules: Sequence[Rule], values: Mapping[str, Any]
) -> dict[str, Any]:
    """Translate an exact recorded reason using its own branch and rule revision only."""
    text = verdict.get("candidate_text")
    if not text:
        return verdict
    if verdict["result"] == "eligible" and text == ALL_ELIGIBLE_TEXT:
        return {**verdict, "candidate_text": "You meet all the requirements for this job."}
    if verdict["result"] not in {"unknown", "not_eligible"}:
        return verdict
    for rule in rules:
        if rule.type != verdict.get("rule_type") or not rule.applies_to(verdict["branch_id"]):
            continue
        try:
            for reason in _possible_reasons(rule, values, verdict["result"]):
                if text == reason.fa:
                    return {**verdict, "candidate_text": reason.en}
        except KeyError, TypeError, ValueError:
            # An incomplete historical snapshot must not hide the original explanation.
            continue
    return verdict


def _check(rule: Rule, answers: Answers, shifts: Sequence[Shift]) -> tuple[Verdict, str] | None:
    """``None`` = rule met; otherwise the result and the applicant-facing reason."""
    p = rule.params
    match rule.type:
        case "branch_choice":
            return None  # structural: only branches the applicant chose are evaluated
        case "legal_min_age":
            band = answers.get("legal_age_band")
            if band in (None, "not_sure"):
                return "unknown", _AGE_UNKNOWN.fa
            return None  # under 15 never reaches evaluation (under-legal-age)
        case "young_worker_limits":
            if answers.get("legal_age_band") != "young_worker":
                return None
            allowed = {s.key for s in shifts if s.young_worker_allowed}
            if allowed.intersection(answers.shift_availability):
                return None
            return "not_eligible", _NIGHT_HOURS.fa
        case "shift_coverage":
            offered = {s.key for s in shifts}
            if offered and not offered.intersection(answers.shift_availability):
                return "not_eligible", _NO_MATCH.fa
            count = answers.get("shift_coverage")
            if not isinstance(count, int) or isinstance(count, bool):
                return "unknown", _COUNT_UNKNOWN.fa
            if count >= p["min_per_week"]:
                return None
            return "not_eligible", _coverage_reason(p, count).fa
        case "start_by":
            raw = answers.get("earliest_start")
            try:
                start = raw if isinstance(raw, date) else date.fromisoformat(str(raw))
            except ValueError:
                return "unknown", _START_UNKNOWN.fa
            deadline = date.fromisoformat(p["date"])
            if start <= deadline:
                return None
            return "not_eligible", _start_reason(deadline, start).fa
        case "document_declared":
            value = answers.get(f"document:{p['doc_type']}")
            if value == "have" or (value == "getting" and p.get("accept_getting", True)):
                return None
            if value in ("getting", "no"):
                return "not_eligible", _document_reason(p["doc_type"], unknown=False).fa
            return "unknown", _document_reason(p["doc_type"], unknown=True).fa
        case "experience_declared":
            value = answers.get("experience_same_role")
            if value not in EXPERIENCE_BANDS:
                return "unknown", _EXPERIENCE_UNKNOWN.fa
            if EXPERIENCE_BANDS.index(value) >= EXPERIENCE_BANDS.index(p["min_band"]):
                return None
            return "not_eligible", _experience_reason(p["min_band"]).fa
        case "custom_yes_no":
            value = answers.get(p["key"])
            if value not in ("yes", "no"):
                return "unknown", _question_reason(p["question"], unknown=True).fa
            if value == p.get("required", "yes"):
                return None
            return "not_eligible", _question_reason(p["question"], unknown=False).fa
    raise RuleError(f"unknown rule type {rule.type!r}")  # pragma: no cover


def evaluate(
    rules: Sequence[Rule],
    answers: Answers,
    shifts: Sequence[Shift],
    *,
    ordering: Sequence[str] = ("applied_at",),
) -> Evaluation:
    """Verdict for every branch the applicant chose, in their order of preference."""
    verdicts: list[BranchVerdict] = []
    for branch_id in answers.branch_prefs:
        failed: tuple[Verdict, str, str] | None = None
        unknown: tuple[Verdict, str, str] | None = None
        for rule in rules:
            if not rule.applies_to(branch_id):
                continue
            outcome = _check(rule, answers, shifts)
            if outcome is None:
                continue
            result, text = outcome
            if result == "not_eligible" and failed is None:
                failed = (result, text, rule.type)
            elif result == "unknown" and unknown is None:
                unknown = (result, text, rule.type)
        chosen = failed or unknown
        if chosen is None:
            verdicts.append(BranchVerdict(branch_id, "eligible", ALL_ELIGIBLE_TEXT))
        else:
            verdicts.append(BranchVerdict(branch_id, chosen[0], chosen[1], chosen[2]))
    evaluation = Evaluation(tuple(verdicts), "")
    return Evaluation(evaluation.verdicts, order_key(answers, evaluation, shifts, ordering))


def order_key(
    answers: Answers, evaluation: Evaluation, shifts: Sequence[Shift], ordering: Sequence[str]
) -> str:
    """A string that sorts applications by the declared keys only (ascending = first)."""
    parts: list[str] = []
    eligible = evaluation.eligible_branch_ids
    for key in ordering:
        if key == "applied_at":
            parts.append(answers.applied_at.isoformat())
        elif key == "branch_preference":
            rank = answers.branch_prefs.index(eligible[0]) if eligible else 99
            parts.append(f"{rank:02d}")
        elif key == "shift_overlap":
            overlap = len({s.key for s in shifts}.intersection(answers.shift_availability))
            parts.append(f"{99 - overlap:02d}")
        elif key == "earliest_start":
            raw = answers.get("earliest_start")
            parts.append(str(raw) if raw else "9999-12-31")
    return "|".join(parts)


def impact_counts(
    rules: Sequence[Rule],
    history: Iterable[tuple[Answers, Sequence[Shift]]],
    *,
    minimum: int = 10,
) -> dict[str, int | None]:
    """How many recent applicants each rule would have excluded (counts only, spec §3).

    ``None`` for every rule when fewer than ``minimum`` applicants exist ("not enough data").
    """
    samples = list(history)
    if len(samples) < minimum:
        return {f"{i}:{r.type}": None for i, r in enumerate(rules)}
    counts: dict[str, int | None] = {}
    for index, rule in enumerate(rules):
        excluded = 0
        for answers, shifts in samples:
            outcome = _check(rule, answers, shifts)
            if outcome is not None and outcome[0] == "not_eligible":
                excluded += 1
        counts[f"{index}:{rule.type}"] = excluded
    return counts


def rules_from_json(data: Iterable[Mapping[str, Any]]) -> list[Rule]:
    """Rebuild stored rules (already validated) without re-adding platform rules."""
    return [
        Rule(
            type=str(item["type"]),
            params=dict(item.get("params") or {}),
            branch_ids=tuple(item["branch_ids"]) if item.get("branch_ids") else None,
            candidate_text=str(item.get("candidate_text") or ""),
        )
        for item in data
    ]


def rules_to_json(rules: Iterable[Rule]) -> list[dict[str, Any]]:
    return [
        {
            "type": r.type,
            "params": dict(r.params),
            "branch_ids": list(r.branch_ids) if r.branch_ids else None,
            "candidate_text": r.candidate_text,
        }
        for r in rules
    ]
