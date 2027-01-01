"""Multi-branch requisitions: shares per branch (openings), transparent pay, rules and lint,
opening and closing in every channel (spec §3 "requisition", "rules and lint", "publishing").
"""

from collections.abc import Sequence
from datetime import timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from fori_api import clock
from fori_api.access import Access
from fori_api.domain import lint as lint_domain
from fori_api.domain import money
from fori_api.domain import roles as system_roles
from fori_api.domain.display import toman
from fori_api.domain.legal import LegalConfig, legal_config
from fori_api.domain.pay import Pay, pay_issues
from fori_api.domain.rules import (
    PLATFORM_RULES,
    Rule,
    RuleError,
    impact_counts,
    normalize_ordering,
    normalize_rules,
    rules_from_json,
    rules_to_json,
)
from fori_api.domain.shifts import overlaps_night, parse_time
from fori_api.domain.tokens import new_token
from fori_api.errors import Problem
from fori_api.ids import new_id
from fori_api.models.candidates import Application
from fori_api.models.hiring import (
    AllocationChange,
    Opening,
    Publication,
    Requisition,
    RoleTemplate,
    RuleSet,
)
from fori_api.models.org import Branch
from fori_api.platform import Platform
from fori_api.problems import invalid_transition
from fori_api.schemas.hiring import PayIn, RuleIn, ShiftIn
from fori_api.services import billing, config, distribution, reference, scheduling, screening
from fori_api.services.common import get
from fori_api.services.events import publish
from fori_api.services.lifecycle import set_status
from fori_api.settings import get_settings

OPEN_APPLICATION = ("submitted", "eligible", "not_eligible", "needs_review", "waitlisted", "booked")


# --- building blocks ----------------------------------------------------------------------------


def pay_json(pay: PayIn) -> dict[str, Any]:
    return {
        "min": pay.min,
        "max": pay.max,
        "period": pay.period,
        "insurance": pay.insurance,
        "basis": pay.basis,
    }


def pay_of(requisition: Requisition) -> Pay:
    p = requisition.pay
    return Pay(
        min=int(p["min"]),
        max=p.get("max"),
        period=p["period"],
        insurance=bool(p.get("insurance")),
        basis=p.get("basis"),
    )


def pay_warning(pay: Pay) -> money.PayWarning | None:
    """A person may mean it, so the page only warns; an assistant is refused (``mcp/pay.py``)."""
    limits = get_settings().pay_limits_toman
    found = money.warning(pay.min // money.RIALS, pay.period, limits)
    return found or money.warning(pay.max and pay.max // money.RIALS, pay.period, limits)


def pay_out(requisition: Requisition) -> dict[str, Any]:
    p = requisition.pay
    pay = pay_of(requisition)
    return {
        "min": {"amount": pay.min, "currency": "IRR"},
        "max": {"amount": pay.max, "currency": "IRR"} if pay.max is not None else None,
        "period": pay.period,
        "insurance": pay.insurance,
        "basis": p.get("basis"),
        "display": pay.display(),
        "warning": pay_warning(pay),
    }


def shifts_json(shifts: Sequence[ShiftIn]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    used: set[str] = set()
    for index, shift in enumerate(shifts):
        key = shift.key or f"s{index + 1}"
        if key in used:
            raise Problem(422, "validation-error", "Invalid input", f"duplicate shift key {key}")
        used.add(key)
        start, end = parse_time(shift.start), parse_time(shift.end)
        result.append(
            {
                "key": key,
                "name": shift.name,
                "weekdays": list(shift.weekdays),
                "start": shift.start,
                "end": shift.end,
                "includes_night_hours": overlaps_night(start, end),
            }
        )
    return result


def checked_rules(
    raw: Sequence[RuleIn] | Sequence[dict[str, Any]], branch_ids: set[str]
) -> list[Rule]:
    items = [r.model_dump() if isinstance(r, RuleIn) else dict(r) for r in raw]
    for index, item in enumerate(items):
        scope = item.get("branch_ids")
        if scope and not set(scope) <= branch_ids:
            raise Problem(
                422,
                "rule-not-allowed",
                "Rule or ordering key not allowed",
                "branch_ids must be branches of this requisition",
                index=index,
            )
    try:
        return normalize_rules(items)
    except RuleError as exc:
        raise Problem(
            422, "rule-not-allowed", "Rule or ordering key not allowed", str(exc), index=exc.index
        ) from exc


def checked_ordering(raw: Sequence[str] | None) -> list[str]:
    try:
        return normalize_ordering(raw)
    except RuleError as exc:
        raise Problem(
            422, "rule-not-allowed", "Rule or ordering key not allowed", str(exc)
        ) from exc


def lint_findings(
    title: str, description: str, rules: Sequence[Rule], extra: tuple[lint_domain.Term, ...] = ()
) -> list[lint_domain.Finding]:
    fields: list[tuple[str, str]] = [("title", title), ("description", description)]
    for index, rule in enumerate(rules):
        if rule.type in PLATFORM_RULES:
            continue
        fields.append((f"rules[{index}].candidate_text", rule.candidate_text))
        if rule.type == "custom_yes_no":
            fields.append((f"rules[{index}].question", str(rule.params.get("question", ""))))
    return lint_domain.lint_fields(fields, extra)


def slug_for(branch: Branch) -> str:
    return f"{branch.code.lower()}-{new_token(6).lower()}"


async def _branches(
    session: AsyncSession, who: Access, branch_ids: Sequence[str], label: str
) -> dict[str, Branch]:
    found = {
        b.id: b
        for b in (
            await session.scalars(select(Branch).where(Branch.id.in_(list(branch_ids))))
        ).all()
    }
    missing = sorted(set(branch_ids) - set(found))
    if missing:
        raise Problem(422, "validation-error", "Unknown branches", branch_ids=missing)
    archived = sorted(b.id for b in found.values() if b.status != "active")
    if archived:
        raise Problem(422, "validation-error", "Archived branches", branch_ids=archived)
    for branch_id in branch_ids:
        who.require(label, branch_id)
    return found


async def _save_rules(
    session: AsyncSession,
    requisition: Requisition,
    rules: list[Rule],
    ordering: list[str],
    user_id: str,
) -> RuleSet:
    findings = lint_findings(
        requisition.title, requisition.description, rules, await reference.lint_extras(session)
    )
    version = requisition.rule_set_version + 1
    row = RuleSet(
        id=new_id("rls"),
        tenant_id=requisition.tenant_id,
        requisition_id=requisition.id,
        version=version,
        rules=rules_to_json(rules),
        ordering=ordering,
        lint_findings=[f.as_dict() for f in findings],
        lint_version=lint_domain.DICTIONARY_VERSION,
        approved_by=user_id,
    )
    session.add(row)
    requisition.rule_set_version = version
    requisition.lint_findings = [f.as_dict() for f in findings]
    await session.flush()
    return row


def role_defaults(template: RoleTemplate | system_roles.SystemRole | None) -> dict[str, Any]:
    if template is None:
        return {}
    if isinstance(template, system_roles.SystemRole):
        return {
            "title": template.title,
            "shifts": list(template.shifts),
            "documents": list(template.documents),
            "rules": list(template.rules),
        }
    return {
        "title": template.title,
        "shifts": list(template.default_shifts),
        "documents": list(template.default_documents),
        "rules": list(template.default_rules),
    }


async def find_template(
    session: AsyncSession, template_id: str | None
) -> RoleTemplate | system_roles.SystemRole | None:
    if not template_id:
        return None
    if template_id in system_roles.BY_KEY:
        return system_roles.BY_KEY[template_id]
    return await get(session, RoleTemplate, template_id)


# --- create, update and view --------------------------------------------------------------------


async def create(
    session: AsyncSession,
    who: Access,
    *,
    title: str | None,
    role_template_id: str | None,
    description: str,
    employment_type: str,
    pay: PayIn,
    shifts: Sequence[ShiftIn],
    required_documents: Sequence[str],
    deadline: Any,
    allocations: Sequence[tuple[str, int]],
    rules: Sequence[RuleIn] | None,
    ordering: Sequence[str] | None,
    channels: Sequence[str] | None,
    created_via: str = "console",
) -> Requisition:
    label = "recruiter" if who.is_hq or who.is_service else "region_manager"
    branches = await _branches(session, who, [a[0] for a in allocations], label)
    template = await find_template(session, role_template_id)
    defaults = role_defaults(template)
    shift_rows = (
        shifts_json(shifts)
        if shifts
        else shifts_json(
            [
                ShiftIn.model_validate({k: v for k, v in s.items() if k != "includes_night_hours"})
                for s in defaults.get("shifts", [])
            ]
        )
    )
    if not shift_rows:
        raise Problem(422, "validation-error", "Invalid input", "at least one shift is required")
    if channels:
        for channel in channels:
            distribution.mode_of(channel)
    org_apply, _ = await config.read(session, "apply")
    requisition = Requisition(
        id=new_id("req"),
        tenant_id=who.tenant_id,
        role_template=role_template_id,
        title=title or str(defaults.get("title") or ""),
        description=description,
        employment_type=employment_type,
        pay=pay_json(pay),
        shifts=shift_rows,
        required_documents=list(required_documents or defaults.get("documents", [])),
        deadline=deadline,
        status="draft",
        channels=list(channels or getattr(org_apply, "default_channels", [])),
        created_by=who.user_id,
        created_via=created_via,
    )
    session.add(requisition)
    await session.flush()
    for branch_id, headcount in allocations:
        session.add(
            Opening(
                id=new_id("opn"),
                tenant_id=who.tenant_id,
                requisition_id=requisition.id,
                branch_id=branch_id,
                headcount=headcount,
                slug=slug_for(branches[branch_id]),
                status="draft",
            )
        )
    raw_rules = rules if rules is not None else defaults.get("rules", [])
    await _save_rules(
        session,
        requisition,
        checked_rules(raw_rules, set(branches)),
        checked_ordering(ordering),
        who.user_id,
    )
    return requisition


async def openings_of(session: AsyncSession, requisition_id: str) -> list[Opening]:
    return list(
        (
            await session.scalars(
                select(Opening)
                .where(Opening.requisition_id == requisition_id)
                .order_by(Opening.created_at, Opening.id)
            )
        ).all()
    )


async def view(session: AsyncSession, requisition: Requisition, who: Access) -> dict[str, Any]:
    openings = await openings_of(session, requisition.id)
    names = {
        b.id: b.name
        for b in (
            await session.scalars(
                select(Branch).where(Branch.id.in_([o.branch_id for o in openings]))
            )
        ).all()
    }
    scope = who.branches("branch_manager")
    visible = [o for o in openings if scope is None or o.branch_id in scope]
    return {
        "id": requisition.id,
        "title": requisition.title,
        "description": requisition.description,
        "role_template": requisition.role_template,
        "employment_type": requisition.employment_type,
        "pay": pay_out(requisition),
        "pay_issues": pay_issues(pay_of(requisition)),
        "pay_confirmed": requisition.pay_confirmed,
        "shifts": requisition.shifts,
        "required_documents": requisition.required_documents,
        "deadline": requisition.deadline,
        "status": requisition.status,
        "rule_set_version": requisition.rule_set_version,
        "channels": requisition.channels,
        "lint_findings": requisition.lint_findings,
        "openings": [
            {
                "id": o.id,
                "branch_id": o.branch_id,
                "branch_name": names.get(o.branch_id, ""),
                "headcount": o.headcount,
                "filled_count": o.filled_count,
                "status": o.status,
                "slug": o.slug,
                "suspended": o.suspended,
            }
            for o in visible
        ],
        "created_via": requisition.created_via,
        "copied_from": requisition.copied_from,
        "opened_at": requisition.opened_at,
        "closed_at": requisition.closed_at,
        "close_reason": requisition.close_reason,
        "version": requisition.version,
        "created_at": requisition.created_at,
    }


async def update(
    session: AsyncSession, requisition: Requisition, changes: dict[str, Any], who: Access
) -> None:
    if requisition.status == "closed":
        raise invalid_transition("closed", "edited")
    stale = False
    if changes.get("title"):
        requisition.title = changes["title"]
    if "description" in changes and changes["description"] is not None:
        requisition.description = changes["description"]
    if changes.get("employment_type"):
        requisition.employment_type = changes["employment_type"]
    if changes.get("pay") is not None:
        requisition.pay = pay_json(PayIn.model_validate(changes["pay"]))
        stale = True
    if changes.get("shifts") is not None:
        requisition.shifts = shifts_json([ShiftIn.model_validate(s) for s in changes["shifts"]])
        stale = True
    if changes.get("required_documents") is not None:
        requisition.required_documents = list(changes["required_documents"])
    if "deadline" in changes:
        requisition.deadline = changes["deadline"]
    if changes.get("channels") is not None:
        for channel in changes["channels"]:
            distribution.mode_of(channel)
        requisition.channels = list(changes["channels"])
    if changes.get("pay_confirmed") is True:
        requisition.pay_confirmed = True
    if stale and requisition.status != "draft":
        for opening in await openings_of(session, requisition.id):
            opening.poster_stale = True
    rules, _ = await screening.current_rules(session, requisition)
    extra = await reference.lint_extras(session)
    requisition.lint_findings = [
        f.as_dict() for f in lint_findings(requisition.title, requisition.description, rules, extra)
    ]
    if changes:
        requisition.review_editors = sorted(set(requisition.review_editors) | {who.user_id})
    requisition.version += 1


# --- rules --------------------------------------------------------------------------------------


async def put_rules(
    session: AsyncSession,
    requisition: Requisition,
    rules: Sequence[RuleIn],
    ordering: Sequence[str] | None,
    who: Access,
) -> RuleSet:
    if requisition.status == "closed":
        raise invalid_transition("closed", "rules changed")
    branch_ids = {o.branch_id for o in await openings_of(session, requisition.id)}
    row = await _save_rules(
        session,
        requisition,
        checked_rules(rules, branch_ids),
        checked_ordering(ordering),
        who.user_id,
    )
    requisition.review_editors = sorted(set(requisition.review_editors) | {who.user_id})
    requisition.version += 1
    return row


def rule_set_out(row: RuleSet) -> dict[str, Any]:
    return {
        "requisition_id": row.requisition_id,
        "version": row.version,
        "rules": [
            {**r, "platform": r["type"] in PLATFORM_RULES}
            for r in rules_to_json(rules_from_json(row.rules))
        ],
        "ordering": row.ordering,
        "lint_findings": row.lint_findings,
        "lint_version": row.lint_version,
        "approved_by": row.approved_by,
        "created_at": row.created_at,
    }


async def preview_rules(
    session: AsyncSession, requisition: Requisition, rules: Sequence[RuleIn]
) -> dict[str, Any]:
    """How many applicants of the last 90 days each rule would have excluded (counts only)."""
    branch_ids = {o.branch_id for o in await openings_of(session, requisition.id)}
    normalized = checked_rules(rules, branch_ids)
    since = clock.now() - timedelta(days=90)
    history = (
        await session.execute(
            select(Application, Requisition)
            .join(Requisition, Requisition.id == Application.requisition_id)
            .where(Application.applied_at >= since)
            .limit(5000)
        )
    ).all()
    samples = [(screening.answers_of(app), screening.shifts_of(req)) for app, req in history]
    counts = impact_counts(normalized, samples)
    return {
        "window_days": 90,
        "applicants": len(samples),
        "enough_data": len(samples) >= 10,
        "impact": [
            {
                "index": i,
                "type": r.type,
                "candidate_text": r.candidate_text,
                "excluded": counts[f"{i}:{r.type}"],
            }
            for i, r in enumerate(normalized)
        ],
    }


async def reevaluate(
    session: AsyncSession, requisition: Requisition, *, dry_run: bool, explain: bool = False
) -> dict[str, Any]:
    """Re-run the current rules on open applications only; bookings stay, never a rejection.
    ``explain`` lists each changed application with the verdicts (rule and reason) behind it."""
    rules, ordering = await screening.current_rules(session, requisition)
    applications = (
        await session.scalars(
            select(Application)
            .where(
                Application.requisition_id == requisition.id,
                Application.status.in_(OPEN_APPLICATION),
            )
            .with_for_update()
        )
    ).all()
    result: dict[str, Any] = {
        "dry_run": dry_run,
        "rule_set_version": requisition.rule_set_version,
        "evaluated": len(applications),
        "changed": 0,
        "to_eligible": 0,
        "to_not_eligible": 0,
        "to_needs_review": 0,
        "flagged_bookings": 0,
    }
    changes: list[dict[str, Any]] = []
    for application in applications:
        evaluation = await screening.evaluate_application(
            session,
            application,
            requisition,
            trigger="reevaluate",
            rules=rules,
            ordering=ordering,
            record=not dry_run,
        )
        new = evaluation.status
        current = application.status
        as_verdict = "eligible" if current in ("eligible", "booked", "waitlisted") else current
        if new == as_verdict:
            continue
        result["changed"] += 1
        result[f"to_{new}"] += 1
        if explain:
            changes.append(
                {
                    "application_id": application.id,
                    "from_status": current,
                    "to_status": new,
                    "booking_flagged": current == "booked",
                    "reasons": [
                        {
                            "branch_id": v["branch_id"],
                            "result": v["result"],
                            "rule_type": v["rule_type"],
                            "reason": v["candidate_text"],
                        }
                        for v in screening.verdicts_json(evaluation)
                    ],
                }
            )
        if current in ("booked", "waitlisted"):
            # a booking or a waitlist place is never cancelled by a rule change: a person checks
            if current == "booked":
                result["flagged_bookings"] += 1
            if not dry_run:
                application.needs_human_check = True
            continue
        if not dry_run:
            await set_status(session, application, new)
    if explain:
        result["changes"] = changes
    return result


# --- opening, pausing, closing ------------------------------------------------------------------


def ensure_publishable(requisition: Requisition, legal: LegalConfig | None = None) -> None:
    legal = legal or legal_config()
    if not requisition.pay_confirmed:
        raise Problem(409, "pay-not-confirmed", "Pay must be confirmed again")
    issues = pay_issues(pay_of(requisition), legal)
    if "range_inverted" in issues:
        raise Problem(422, "validation-error", "Invalid input", "pay max is below pay min")
    if "below_minimum" in issues:
        minimum = legal.min_wage_for(requisition.pay["period"])
        raise Problem(
            422,
            "pay-below-minimum",
            "Pay is below the legal minimum",
            f"حداقل دستمزد قانونی {toman(minimum)} است؛ یا دستمزد را اصلاح کنید "
            "یا بنویسید چطور حساب شده "
            "(مثلاً پاره‌وقت ساعتی).",
            minimum={"amount": minimum, "currency": "IRR"},
        )
    blocking = [f for f in requisition.lint_findings if f.get("severity") == "block"]
    if blocking:
        raise Problem(
            422,
            "discriminatory-term",
            "The ad contains a discriminatory term",
            findings=blocking,
        )


async def open_opening(
    session: AsyncSession,
    platform: Platform,
    *,
    requisition: Requisition,
    opening: Opening,
    channels: Sequence[str],
) -> list[Publication]:
    if opening.suspended:
        raise Problem(409, "opening-closed", "Suspended by Resana after a report")
    branch = await get(session, Branch, opening.branch_id)
    await billing.ensure_active_branch(session, platform, opening.tenant_id, branch.id)
    opening.status = "open"
    opening.published_at = opening.published_at or clock.now()
    opening.closed_at = None
    opening.close_reason = None
    opening.version += 1
    publications = await distribution.publish_opening(
        session,
        platform,
        opening=opening,
        requisition=requisition,
        branch=branch,
        channels=list(channels),
    )
    publish(
        session,
        "fori.job.published",
        tenant_id=opening.tenant_id,
        opening_id=opening.id,
        requisition_id=requisition.id,
        branch_id=branch.id,
        channels=distribution.published_channels(publications),
        published_at=clock.now(),
    )
    await scheduling.generate(
        session, platform, tenant_id=opening.tenant_id, branch_ids=[branch.id]
    )
    return publications


async def close_opening(
    session: AsyncSession,
    platform: Platform,
    *,
    requisition: Requisition,
    opening: Opening,
    reason: str,
) -> None:
    if opening.status in ("closed", "filled") and reason != "paused":
        return
    now = clock.now()
    opening.status = {"paused": "paused", "filled": "filled"}.get(reason, "closed")
    if reason != "paused":
        opening.closed_at = now
        opening.close_reason = reason
        await distribution.close_opening_channels(
            session, platform, opening=opening, requisition=requisition
        )
    opening.version += 1
    publish(
        session,
        "fori.job.closed",
        tenant_id=opening.tenant_id,
        opening_id=opening.id,
        requisition_id=requisition.id,
        branch_id=opening.branch_id,
        reason=reason,
        filled_count=opening.filled_count,
        closed_at=now,
    )


async def open_requisition(
    session: AsyncSession,
    platform: Platform,
    requisition: Requisition,
    *,
    branch_ids: Sequence[str] | None = None,
    channels: Sequence[str] | None = None,
) -> list[Publication]:
    if requisition.status not in ("draft", "paused"):
        raise invalid_transition(requisition.status, "open")
    ensure_publishable(requisition, await reference.legal(session))
    if requisition.status == "draft":
        await billing.ensure_open_requisition_slot(session, platform, requisition.tenant_id)
    if requisition.rule_set_version == 0:
        await _save_rules(
            session, requisition, normalize_rules([]), ["applied_at"], requisition.created_by
        )
    wanted = list(channels or requisition.channels)
    for channel in wanted:
        distribution.mode_of(channel)
    publications: list[Publication] = []
    for opening in await openings_of(session, requisition.id):
        if branch_ids and opening.branch_id not in branch_ids:
            continue
        if opening.status in ("draft", "paused"):
            publications += await open_opening(
                session, platform, requisition=requisition, opening=opening, channels=wanted
            )
    requisition.status = "open"
    requisition.opened_at = requisition.opened_at or clock.now()
    requisition.version += 1
    return publications


async def pause_requisition(
    session: AsyncSession, platform: Platform, requisition: Requisition
) -> None:
    if requisition.status != "open":
        raise invalid_transition(requisition.status, "paused")
    for opening in await openings_of(session, requisition.id):
        if opening.status == "open":
            await close_opening(
                session, platform, requisition=requisition, opening=opening, reason="paused"
            )
    requisition.status = "paused"
    requisition.version += 1


async def close_requisition(
    session: AsyncSession, platform: Platform, requisition: Requisition, *, reason: str = "closed"
) -> None:
    if requisition.status == "closed":
        return
    for opening in await openings_of(session, requisition.id):
        if opening.status in ("open", "paused", "draft"):
            await close_opening(
                session, platform, requisition=requisition, opening=opening, reason=reason
            )
    requisition.status = "closed"
    requisition.closed_at = clock.now()
    requisition.close_reason = reason
    requisition.version += 1


async def after_fill(
    session: AsyncSession, platform: Platform, requisition: Requisition, opening: Opening
) -> None:
    """An opening reached its headcount: close it (if configured) and maybe the requisition."""
    settings = await config.effective(session, opening.branch_id)
    if opening.filled_count >= opening.headcount and settings.scheduling.auto_close_on_fill:
        await close_opening(
            session, platform, requisition=requisition, opening=opening, reason="filled"
        )
        remaining = [
            o for o in await openings_of(session, requisition.id) if o.status in ("open", "paused")
        ]
        if not remaining and requisition.status in ("open", "paused"):
            requisition.status = "filled"
            requisition.closed_at = clock.now()
            requisition.close_reason = "filled"
            requisition.version += 1


async def duplicate(session: AsyncSession, requisition: Requisition, who: Access) -> Requisition:
    """Copy for the next peak: rules re-linted with today's dictionary, pay to be re-approved."""
    copy = Requisition(
        id=new_id("req"),
        tenant_id=requisition.tenant_id,
        role_template=requisition.role_template,
        title=requisition.title,
        description=requisition.description,
        employment_type=requisition.employment_type,
        pay=dict(requisition.pay),
        shifts=list(requisition.shifts),
        required_documents=list(requisition.required_documents),
        deadline=None,
        status="draft",
        channels=list(requisition.channels),
        created_by=who.user_id,
        copied_from=requisition.id,
        pay_confirmed=False,
    )
    session.add(copy)
    await session.flush()
    openings = await openings_of(session, requisition.id)
    branches = {
        b.id: b
        for b in (
            await session.scalars(
                select(Branch).where(
                    Branch.id.in_([o.branch_id for o in openings]), Branch.status == "active"
                )
            )
        ).all()
    }
    for opening in openings:
        branch = branches.get(opening.branch_id)
        if branch is None:
            continue
        session.add(
            Opening(
                id=new_id("opn"),
                tenant_id=copy.tenant_id,
                requisition_id=copy.id,
                branch_id=opening.branch_id,
                headcount=opening.headcount,
                slug=slug_for(branch),
                status="draft",
            )
        )
    rules, ordering = await screening.current_rules(session, requisition)
    custom = []
    for rule in rules_to_json(rules):
        if rule["type"] in PLATFORM_RULES:
            continue
        if rule["branch_ids"]:
            scope = [bid for bid in rule["branch_ids"] if bid in branches]
            if not scope:
                continue
            rule["branch_ids"] = scope
        custom.append(rule)
    await _save_rules(session, copy, checked_rules(custom, set(branches)), ordering, who.user_id)
    return copy


async def put_allocations(
    session: AsyncSession,
    platform: Platform,
    requisition: Requisition,
    items: Sequence[tuple[str, int]],
    reason: str,
    who: Access,
) -> int:
    """Headcount per branch; never below the filled count; history kept. Returns reopen tasks."""
    if requisition.status == "closed":
        raise invalid_transition("closed", "allocations changed")
    label = "recruiter" if who.is_hq else "region_manager"
    openings = {o.branch_id: o for o in await openings_of(session, requisition.id)}
    wanted = dict(items)
    branches = await _branches(session, who, list(wanted), label)
    for branch_id in openings:
        if branch_id not in wanted:
            who.require(label, branch_id)
    reopen_tasks = 0
    for branch_id, headcount in wanted.items():
        opening = openings.get(branch_id)
        if opening is None:
            opening = Opening(
                id=new_id("opn"),
                tenant_id=requisition.tenant_id,
                requisition_id=requisition.id,
                branch_id=branch_id,
                headcount=headcount,
                slug=slug_for(branches[branch_id]),
                status="draft",
            )
            session.add(opening)
            await session.flush()
            _history(session, requisition, branch_id, 0, headcount, reason, who)
            if requisition.status == "open":
                await open_opening(
                    session,
                    platform,
                    requisition=requisition,
                    opening=opening,
                    channels=requisition.channels,
                )
            continue
        if headcount == opening.headcount:
            continue
        if headcount < opening.filled_count:
            raise Problem(
                422,
                "headcount-below-filled",
                "Headcount below the filled count",
                branch_id=branch_id,
                filled_count=opening.filled_count,
            )
        _history(session, requisition, branch_id, opening.headcount, headcount, reason, who)
        opening.headcount = headcount
        opening.version += 1
        if opening.status == "filled" and headcount > opening.filled_count:
            if who.is_hq:
                await open_opening(
                    session,
                    platform,
                    requisition=requisition,
                    opening=opening,
                    channels=requisition.channels,
                )
                if requisition.status == "filled":
                    requisition.status = "open"
            else:
                session.add(
                    scheduling.new_task(
                        tenant_id=requisition.tenant_id,
                        branch_id=branch_id,
                        kind="reopen_headcount",
                        ref=opening.id,
                        title="باز کردن دوباره‌ی آگهی شعبه بعد از زیاد شدن تعداد نفر (تأیید ستاد)",
                        due_in=timedelta(days=1),
                        data={"requisition_id": requisition.id, "headcount": headcount},
                    )
                )
                reopen_tasks += 1
    for branch_id, opening in openings.items():
        if branch_id in wanted:
            continue
        if opening.filled_count > 0:
            raise Problem(
                422,
                "headcount-below-filled",
                "Headcount below the filled count",
                branch_id=branch_id,
                filled_count=opening.filled_count,
            )
        _history(session, requisition, branch_id, opening.headcount, 0, reason, who)
        if opening.status in ("open", "paused"):
            await close_opening(
                session, platform, requisition=requisition, opening=opening, reason="closed"
            )
        else:
            opening.status = "closed"
    requisition.review_editors = sorted(set(requisition.review_editors) | {who.user_id})
    requisition.version += 1
    return reopen_tasks


def _history(
    session: AsyncSession,
    requisition: Requisition,
    branch_id: str,
    before: int,
    after: int,
    reason: str,
    who: Access,
) -> None:
    session.add(
        AllocationChange(
            id=new_id("alc"),
            tenant_id=requisition.tenant_id,
            requisition_id=requisition.id,
            branch_id=branch_id,
            from_headcount=before,
            to_headcount=after,
            changed_by=who.user_id,
            reason=reason,
        )
    )


async def allocation_history(session: AsyncSession, requisition_id: str) -> list[dict[str, Any]]:
    rows = await session.scalars(
        select(AllocationChange)
        .where(AllocationChange.requisition_id == requisition_id)
        .order_by(AllocationChange.created_at)
    )
    return [
        {
            "branch_id": r.branch_id,
            "from_headcount": r.from_headcount,
            "to_headcount": r.to_headcount,
            "changed_by": r.changed_by,
            "reason": r.reason,
            "at": r.created_at,
        }
        for r in rows.all()
    ]


async def count_open(session: AsyncSession) -> int:
    return int(
        await session.scalar(
            select(func.count()).select_from(Requisition).where(Requisition.status == "open")
        )
        or 0
    )
