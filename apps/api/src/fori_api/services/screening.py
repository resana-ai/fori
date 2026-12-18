"""The ``fori-screening`` module: evaluate an application against its requisition's current rule
set and keep the verdict history (spec §4 fori-api, §5 EligibilityResult).

Only structured answers feed the rules; the result per chosen branch is eligible / not eligible /
unknown with the applicant-facing text of the rule. Nothing here rejects anyone.
"""

from collections.abc import Sequence
from datetime import time
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from fori_api.domain.rules import (
    Answers,
    Evaluation,
    Rule,
    evaluate,
    normalize_ordering,
    normalize_rules,
    rules_from_json,
)
from fori_api.domain.shifts import Shift, parse_time
from fori_api.ids import new_id
from fori_api.models.candidates import Application, EligibilityResult
from fori_api.models.hiring import Requisition, RuleSet


def shifts_of(requisition: Requisition) -> list[Shift]:
    return [
        Shift(
            key=s["key"],
            name=s["name"],
            start=parse_time(s["start"]),
            end=parse_time(s["end"]),
            weekdays=tuple(s.get("weekdays") or (0, 1, 2, 3, 4, 5)),
        )
        for s in requisition.shifts
    ]


def shift_json(
    key: str, name: str, weekdays: Sequence[int], start: time, end: time
) -> dict[str, Any]:
    from fori_api.domain.shifts import overlaps_night

    return {
        "key": key,
        "name": name,
        "weekdays": list(weekdays),
        "start": f"{start:%H:%M}",
        "end": f"{end:%H:%M}",
        "includes_night_hours": overlaps_night(start, end),
    }


async def rule_set(session: AsyncSession, requisition: Requisition) -> RuleSet | None:
    if requisition.rule_set_version == 0:
        return None
    return await session.scalar(
        select(RuleSet).where(
            RuleSet.requisition_id == requisition.id,
            RuleSet.version == requisition.rule_set_version,
        )
    )


async def current_rules(
    session: AsyncSession, requisition: Requisition
) -> tuple[list[Rule], list[str]]:
    row = await rule_set(session, requisition)
    if row is None:
        return normalize_rules([]), normalize_ordering(None)
    return rules_from_json(row.rules), list(row.ordering)


def answers_of(application: Application) -> Answers:
    return Answers(
        branch_prefs=tuple(application.branch_prefs),
        shift_availability=tuple(application.shift_availability),
        values=dict(application.answers),
        applied_at=application.applied_at,
    )


def verdicts_json(evaluation: Evaluation) -> list[dict[str, Any]]:
    return [
        {
            "branch_id": v.branch_id,
            "result": v.result,
            "candidate_text": v.candidate_text,
            "rule_type": v.rule_type,
        }
        for v in evaluation.verdicts
    ]


async def evaluate_application(
    session: AsyncSession,
    application: Application,
    requisition: Requisition,
    *,
    trigger: str,
    rules: list[Rule] | None = None,
    ordering: list[str] | None = None,
    version: int | None = None,
    record: bool = True,
) -> Evaluation:
    if rules is None or ordering is None:
        rules, ordering = await current_rules(session, requisition)
    evaluation = evaluate(rules, answers_of(application), shifts_of(requisition), ordering=ordering)
    if record:
        application.verdicts = verdicts_json(evaluation)
        application.order_key = evaluation.order_key
        application.rule_set_version = (
            version if version is not None else requisition.rule_set_version
        )
        session.add(
            EligibilityResult(
                id=new_id("elr"),
                tenant_id=application.tenant_id,
                application_id=application.id,
                rule_set_version=application.rule_set_version,
                verdicts=application.verdicts,
                order_key=evaluation.order_key,
                trigger=trigger,
            )
        )
    return evaluation
