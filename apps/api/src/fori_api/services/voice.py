"""Voice screening seam (README "AI and agents", ADR 0019).

Fori never calls anyone itself and runs no voice stack. When a person approves an agent's
``request_voice_screening``, Fori publishes ``fori.voice_screening.requested`` with the questions
the applicant left open; Resana's realtime layer places the call and answers with
``core.realtime.screening.completed``. The answers only fill what is missing — an answer the
applicant gave in the form is never overwritten — and the same explainable rules decide again.
Only for deployments that provide a legacy dispatcher and explicitly enable voice screening.
"""

from typing import Any

import structlog
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from fori_api import clock
from fori_api.domain.rules import DOCUMENT_TYPES, EXPERIENCE_BANDS, EXPERIENCE_LABELS, Rule
from fori_api.errors import Problem
from fori_api.ids import new_id
from fori_api.models.agents import VoiceScreening
from fori_api.models.candidates import Application
from fori_api.models.hiring import Requisition
from fori_api.schemas.public import AnswerIn
from fori_api.services import screening
from fori_api.services.apply import answer_values
from fori_api.services.common import bind_tenant
from fori_api.services.events import audit, publish
from fori_api.services.lifecycle import set_status
from fori_api.settings import get_settings

log = structlog.get_logger()

DECLARATION_LABELS = {"have": "دارم", "getting": "در حال گرفتن", "no": "ندارم"}
RE_EVALUATED = ("submitted", "eligible", "not_eligible", "needs_review")


def enabled() -> None:
    if not get_settings().voice_available:
        raise Problem(
            409, "integration-unavailable", "Integration not enabled", integration="voice_screening"
        )


def _question(rule: Rule) -> dict[str, Any] | None:
    p = rule.params
    match rule.type:
        case "shift_coverage":
            return {
                "question_id": "shift_coverage",
                "text": "در هفته چند شیفت می‌توانید سر کار بیایید؟",
                "answer_type": "number",
                "choices": [],
            }
        case "start_by":
            return {
                "question_id": "earliest_start",
                "text": "از چه تاریخی می‌توانید کار را شروع کنید؟",
                "answer_type": "text",
                "choices": [],
            }
        case "document_declared":
            return {
                "question_id": f"document:{p['doc_type']}",
                "text": f"آیا {DOCUMENT_TYPES[p['doc_type']]} دارید؟",
                "answer_type": "choice",
                "choices": list(DECLARATION_LABELS),
            }
        case "experience_declared":
            return {
                "question_id": "experience_same_role",
                "text": "در همین کار چقدر سابقه دارید؟ "
                + "، ".join(EXPERIENCE_LABELS[b] for b in EXPERIENCE_BANDS),
                "answer_type": "choice",
                "choices": list(EXPERIENCE_BANDS),
            }
        case "custom_yes_no":
            return {
                "question_id": str(p["key"]),
                "text": str(p["question"]),
                "answer_type": "yes_no",
                "choices": ["yes", "no"],
            }
    return None  # age and shifts are asked in the form only


async def open_questions(
    session: AsyncSession, application: Application, requisition: Requisition
) -> list[dict[str, Any]]:
    """The questions whose answer the rules need and the application does not have."""
    rules, _ = await screening.current_rules(session, requisition)
    asked: dict[str, dict[str, Any]] = {}
    for rule in rules:
        question = _question(rule)
        if question and application.answers.get(question["question_id"]) in (None, ""):
            asked.setdefault(question["question_id"], question)
    return list(asked.values())


async def active(session: AsyncSession, application_id: str) -> VoiceScreening | None:
    return await session.scalar(
        select(VoiceScreening).where(
            VoiceScreening.application_id == application_id,
            VoiceScreening.status == "requested",
        )
    )


async def start(
    session: AsyncSession,
    *,
    application: Application,
    requisition: Requisition,
    language: str,
    requested_by: str,
    action_id: str | None,
) -> VoiceScreening:
    """Ask Resana's realtime layer for the call (after a person approved it)."""
    enabled()
    if await active(session, application.id) is not None:
        raise Problem(409, "invalid-transition", "A voice screening is already waiting")
    questions = await open_questions(session, application, requisition)
    if not questions:
        raise Problem(409, "invalid-transition", "Nothing is missing from this application")
    row = VoiceScreening(
        id=new_id("vsc"),
        tenant_id=application.tenant_id,
        application_id=application.id,
        language=language,
        question_ids=[q["question_id"] for q in questions],
        requested_by=requested_by,
        agent_action_id=action_id,
    )
    session.add(row)
    await session.flush()
    publish(
        session,
        "fori.voice_screening.requested",
        tenant_id=application.tenant_id,
        screening_id=row.id,
        application_id=application.id,
        language=language,
        questions=questions,
        consent_grant_id=application.grant_id,
        requested_at=clock.now(),
    )
    return row


async def on_completed(session: AsyncSession, data: dict[str, Any]) -> None:
    """``core.realtime.screening.completed``: keep the answers, fill the gaps, decide again."""
    tenant_id, ref = str(data.get("tenant_id") or ""), str(data.get("ref") or "")
    if not tenant_id or not ref:
        return
    await bind_tenant(session, tenant_id)
    row = await session.get(VoiceScreening, ref, with_for_update=True)
    if row is None or row.tenant_id != tenant_id or row.status != "requested":
        return  # unknown, or already recorded: a redelivery changes nothing
    status = data.get("status")
    row.status = status if status in ("completed", "failed", "unanswered") else "failed"
    row.transcript_file_id = data.get("transcript_file_id")
    row.completed_at = clock.now()
    application = await session.get(Application, row.application_id, with_for_update=True)
    if application is None or row.status != "completed":
        return
    asked = set(row.question_ids)
    items: list[AnswerIn] = []
    for answer in data.get("answers") or []:
        if not isinstance(answer, dict) or answer.get("question_id") not in asked:
            continue
        value = answer.get("value")
        if isinstance(value, bool):
            value = "yes" if value else "no"
        try:
            items.append(AnswerIn(question_id=answer["question_id"], value=value))
        except ValidationError:
            log.warning("voice_answer_invalid", screening_id=row.id)
    try:
        values = answer_values(items)
    except Problem:
        values = {}
    conflicts = [
        key
        for key, value in values.items()
        if application.answers.get(key) not in (None, "", value)
    ]
    filled = {k: v for k, v in values.items() if application.answers.get(k) in (None, "")}
    row.answers = values
    if conflicts:
        application.needs_human_check = True
    if filled:
        application.answers = {**application.answers, **filled}
        requisition = await session.get(Requisition, application.requisition_id)
        if requisition is not None:
            evaluation = await screening.evaluate_application(
                session, application, requisition, trigger="voice"
            )
            if application.status in RE_EVALUATED:
                await set_status(session, application, evaluation.status)
            else:
                application.needs_human_check = True
    audit(
        session,
        None,
        tenant_id=tenant_id,
        action="voice_screening.completed",
        target=application.id,
        details={"screening_id": row.id, "filled": sorted(filled), "conflicts": sorted(conflicts)},
    )
