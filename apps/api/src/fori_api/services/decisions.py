"""Human decisions after the interview (spec §3 "branch app"): offer, trial, hold, reject — with a
closed list of reject reasons, a 10-minute undo while nothing was sent, outcome messages that go
out only after a person confirms them, and offline decisions that never overwrite newer ones.
"""

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from fori_api import clock
from fori_api.access import Access
from fori_api.errors import Problem
from fori_api.ids import new_id
from fori_api.models.candidates import Application
from fori_api.models.decisions import Decision, Offer
from fori_api.models.hiring import Requisition
from fori_api.models.scheduling import Booking
from fori_api.platform import Platform
from fori_api.problems import human_required, invalid_transition
from fori_api.services import config, messaging, offers, scheduling, tokens
from fori_api.services.common import get
from fori_api.services.events import audit
from fori_api.services.lifecycle import set_status

REJECT_REASONS = (
    "skills_in_interview",
    "shift_mismatch",
    "withdrew_in_session",
    "trial_no_show",
    "other",
)
DECIDABLE = ("interviewed", "trial", "on_hold")
UNDO_WINDOW = timedelta(minutes=10)


class Conflict(Exception):  # noqa: N818 — an offline item that lost to a newer server decision
    pass


async def decision_branch(session: AsyncSession, application: Application) -> str:
    return await offers.branch_for(session, application)


async def decide(
    session: AsyncSession,
    platform: Platform,
    who: Access,
    *,
    application: Application,
    type: str,
    reason_code: str | None,
    note: str | None,
    offline_at: datetime | None = None,
) -> Decision:
    if not who.principal.is_human:
        raise human_required()
    if type not in ("offer", "trial", "hold", "reject"):
        raise Problem(422, "validation-error", "Invalid input", "type")
    branch_id = await decision_branch(session, application)
    who.require("branch_manager", branch_id)
    if type == "reject":
        if reason_code not in REJECT_REASONS:
            raise Problem(
                422, "validation-error", "Invalid input", "reason_code from the closed list"
            )
        if reason_code == "other" and not (note and note.strip()):
            raise Problem(
                422, "validation-error", "Invalid input", "a note is required for «other»"
            )
    if offline_at is not None:
        newer = await session.scalar(
            select(Decision.id).where(
                Decision.application_id == application.id,
                Decision.undone_at.is_(None),
                Decision.decided_at > offline_at,
            )
        )
        if newer is not None:
            raise Conflict("a newer decision exists on the server")
    if application.status not in DECIDABLE:
        if offline_at is not None:
            raise Conflict(f"application is {application.status}")
        raise invalid_transition(application.status, type)
    decision = Decision(
        id=new_id("dec"),
        tenant_id=application.tenant_id,
        application_id=application.id,
        branch_id=branch_id,
        type=type,
        reason_code=reason_code if type == "reject" else None,
        note=note,
        decided_by=who.user_id,
        decided_at=offline_at or clock.now(),
        previous_status=application.status,
        synced_from_offline=offline_at is not None,
    )
    session.add(decision)
    if type == "trial":
        await set_status(session, application, "trial")
    elif type == "hold":
        if application.status != "on_hold":
            await set_status(session, application, "on_hold")
    elif type == "offer":
        live = await session.scalar(
            select(Offer.id).where(
                Offer.application_id == application.id,
                Offer.status.in_(("draft", "sent", "accepted")),
            )
        )
        if live is None:
            draft = await offers.draft(session, who, application=application)
            session.info["draft_offer"] = draft.id
    else:
        settings = await config.effective(session, branch_id)
        application.pending_outcome = "queued"
        application.outcome_due_at = clock.now() + timedelta(
            hours=settings.scheduling.outcome_delay_hours
        )
    await session.flush()
    audit(
        session,
        who.principal,
        tenant_id=application.tenant_id,
        action=f"decision.{type}",
        target=application.id,
        details={"decision_id": decision.id, "reason_code": decision.reason_code},
    )
    return decision


async def undo(session: AsyncSession, who: Access, decision: Decision) -> Application:
    """Within 10 minutes and only while no message went out about it."""
    if decision.decided_by != who.user_id:
        raise Problem(403, "forbidden", "Only the person who decided can undo")
    if decision.undone_at is not None:
        raise Problem(409, "invalid-transition", "Already undone")
    if clock.now() - decision.decided_at > UNDO_WINDOW:
        raise Problem(409, "undo-window-passed", "The undo window has passed")
    application = await get(session, Application, decision.application_id, lock=True)
    if decision.messaged or application.pending_outcome == "sent":
        raise Problem(409, "undo-window-passed", "A message about it already went out")
    if decision.type == "offer":
        rows = (
            await session.scalars(select(Offer).where(Offer.application_id == application.id))
        ).all()
        if any(o.status in ("sent", "accepted") for o in rows):
            raise Problem(409, "undo-window-passed", "The offer was already sent")
        for offer in rows:
            if offer.status == "draft":
                offer.status = "withdrawn"
    if decision.type == "reject":
        application.pending_outcome = None
        application.outcome_due_at = None
    if application.status != decision.previous_status:
        application.status = decision.previous_status
        application.status_changed_at = clock.now()
    decision.undone_at = clock.now()
    return application


async def outcome_queue(session: AsyncSession) -> int:
    """Hourly: rejected or never-offered applicants move to «ready outcome messages»."""
    now = clock.now()
    ready = 0
    for application in (
        await session.scalars(
            select(Application).where(
                Application.pending_outcome == "queued", Application.outcome_due_at <= now
            )
        )
    ).all():
        application.pending_outcome = "ready"
        ready += 1
    closed = (
        await session.execute(
            select(Application, Requisition)
            .join(Requisition, Requisition.id == Application.requisition_id)
            .where(
                Requisition.status.in_(("closed", "filled")),
                Application.status.in_(
                    (
                        "eligible",
                        "not_eligible",
                        "needs_review",
                        "waitlisted",
                        "booked",
                        "interviewed",
                        "trial",
                        "on_hold",
                    )
                ),
                Application.pending_outcome.is_(None),
            )
        )
    ).all()
    for application, requisition in closed:
        settings = await config.effective(
            session, application.branch_prefs[0] if application.branch_prefs else None
        )
        due = (requisition.closed_at or now) + timedelta(
            hours=settings.scheduling.outcome_delay_hours
        )
        application.pending_outcome = "ready" if due <= now else "queued"
        application.outcome_due_at = due
        ready += application.pending_outcome == "ready"
    return ready


async def confirm_outcomes(
    session: AsyncSession, who: Access, *, application_ids: list[str], expected_count: int
) -> dict[str, Any]:
    """A person confirms the reviewed list; only then are people told and marked rejected."""
    if not who.principal.is_human:
        raise human_required()
    ids = list(dict.fromkeys(application_ids))
    if len(ids) != expected_count:
        raise Problem(409, "list-changed", "The list changed since it was reviewed", count=len(ids))
    rows = (
        await session.scalars(select(Application).where(Application.id.in_(ids)).with_for_update())
    ).all()
    if len(rows) != len(ids) or any(a.pending_outcome != "ready" for a in rows):
        raise Problem(409, "list-changed", "The list changed since it was reviewed")
    sent = []
    for application in rows:
        branch_id = (application.branch_prefs or [""])[0]
        who.require("branch_manager", branch_id)
        booking = await scheduling.active_booking(session, application.id)
        if booking is not None:
            booking = await session.get(
                Booking, booking.id, with_for_update=True, populate_existing=True
            )
            if booking is not None:
                await scheduling.cancel(
                    session, booking=booking, application=application, reason="branch"
                )
        await set_status(session, application, "rejected")
        application.pending_outcome = "sent"
        for decision in (
            await session.scalars(
                select(Decision).where(
                    Decision.application_id == application.id,
                    Decision.type == "reject",
                    Decision.undone_at.is_(None),
                )
            )
        ).all():
            decision.messaged = True
        portal = await tokens.issue(session, application, "portal")
        await messaging.queue(
            session,
            application=application,
            kind="outcome",
            variables={"portal_url": scheduling.apply_url(f"/me/{portal}")},
            key=f"{application.id}:outcome",
            ref_id=application.id,
        )
        audit(
            session,
            who.principal,
            tenant_id=application.tenant_id,
            action="outcome.confirmed",
            target=application.id,
        )
        sent.append(application.id)
    return {"confirmed": sent, "count": len(sent)}
