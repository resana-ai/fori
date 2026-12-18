"""Finding another person for a seat that is free again (a lost offer, a person who did not start).

``offers.after_loss`` opens the search; a manager can also open one for any seat still missing.
The list holds the people of the same requisition who are still in the process, in an order made
only of facts the manager sees next to each name: the shift suits them, they were already
interviewed, they chose this branch, how far their nearest chosen branch is, and who applied
first. There is no score, and missed interviews are not part of it. A person picks whom to ask; the
first yes takes the seat; the offer that follows is a normal draft that a person reviews and sends.
"""

from datetime import date, timedelta
from math import asin, cos, radians, sin, sqrt
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from fori_api import clock
from fori_api.access import Access
from fori_api.domain import quiet_hours
from fori_api.domain.display import TEHRAN, day_month, local
from fori_api.domain.shifts import overlaps_night, parse_time
from fori_api.errors import Problem
from fori_api.ids import new_id
from fori_api.models.candidates import Applicant, Application
from fori_api.models.decisions import Offer, Replacement, ReplacementInvite
from fori_api.models.hiring import Opening, Requisition
from fori_api.models.org import Branch
from fori_api.models.work import Task
from fori_api.problems import human_required, invalid_transition
from fori_api.services import config, messaging, offers, scheduling, tokens
from fori_api.services.common import cipher, get
from fori_api.services.events import audit

# still in the process and not on the way to an interview or an offer of their own
ASKABLE = ("eligible", "waitlisted", "interviewed", "trial", "on_hold")
MAX_CANDIDATES = 50
MAX_ASKED = 20


def distance_km(a: dict[str, float] | None, b: dict[str, float] | None) -> float | None:
    """Great-circle distance between two branches; None when either has no position."""
    if not a or not b:
        return None
    lat1, lng1, lat2, lng2 = (radians(v) for v in (a["lat"], a["lng"], b["lat"], b["lng"]))
    h = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lng2 - lng1) / 2) ** 2
    return round(2 * 6371 * asin(sqrt(h)), 1)


def order(facts: dict[str, Any]) -> tuple[Any, ...]:
    """The order of the list, in the words of the page: shift, seen, branch, distance, applied."""
    away = facts["distance_km"]
    return (
        not facts["shift_suits"],
        not facts["interviewed"],
        not facts["chose_branch"],
        away if away is not None else float("inf"),
        facts["applied_at"],
    )


def _shift(requisition: Requisition, key: str) -> dict[str, Any]:
    for shift in requisition.shifts:
        if shift["key"] == key:
            return dict(shift)
    raise Problem(422, "validation-error", "Unknown shift", shift=key)


def _gap(opening: Opening, replacement: Replacement | None = None) -> int:
    held = 1 if replacement is not None and not replacement.seat_free else 0
    return opening.headcount - opening.filled_count + held


async def start(
    session: AsyncSession, who: Access, *, opening: Opening, shift_key: str, start_date: date
) -> Replacement:
    """A search a manager opens by hand for a seat that is still missing."""
    who.require("branch_manager", opening.branch_id)
    requisition = await get(session, Requisition, opening.requisition_id)
    _shift(requisition, shift_key)
    if start_date <= clock.now().astimezone(TEHRAN).date():
        raise Problem(422, "validation-error", "Invalid input", "The start must be after today")
    if requisition.status == "closed" or _gap(opening) <= 0:
        raise Problem(409, "no-free-seat", "This branch has no free seat")
    row = Replacement(
        id=new_id("rpl"),
        tenant_id=who.tenant_id,
        opening_id=opening.id,
        branch_id=opening.branch_id,
        reason="manual",
        shift_key=shift_key,
        start_date=start_date,
        created_by=who.user_id,
    )
    session.add(row)
    await session.flush()
    _audit(session, who, "replacement.opened", row)
    return row


def _audit(session: AsyncSession, who: Access, action: str, row: Replacement, **more: Any) -> None:
    audit(
        session,
        who.principal,
        tenant_id=row.tenant_id,
        action=action,
        target=row.id,
        details={"opening_id": row.opening_id, **more},
    )


async def candidates(
    session: AsyncSession, row: Replacement, *, limit: int = MAX_CANDIDATES
) -> list[dict[str, Any]]:
    """Who can be asked, best fit of the facts first: ``application``, ``applicant``, ``facts``."""
    opening = await get(session, Opening, row.opening_id)
    requisition = await get(session, Requisition, opening.requisition_id)
    shift = _shift(requisition, row.shift_key)
    night = overlaps_night(parse_time(shift["start"]), parse_time(shift["end"]))
    lost = await session.get(Offer, row.offer_id) if row.offer_id else None
    asked = select(ReplacementInvite.application_id).where(
        ReplacementInvite.replacement_id == row.id
    )
    with_offer = select(Offer.application_id).where(Offer.status.in_(("draft", "sent", "accepted")))
    stmt = (
        select(Application, Applicant)
        .join(Applicant, Applicant.id == Application.applicant_id)
        .where(
            Application.requisition_id == requisition.id,
            Application.status.in_(ASKABLE),
            Application.pending_outcome.is_(None),
            Application.needs_human_check.is_(False),
            Application.id.not_in(asked),
            Application.id.not_in(with_offer),
            Applicant.anonymized_at.is_(None),
        )
    )
    if lost is not None:
        stmt = stmt.where(Application.id != lost.application_id)
    if night:  # the law, not a preference: no night work under 18
        stmt = stmt.where(Applicant.legal_age_band == "adult")
    people = (await session.execute(stmt)).all()
    wanted = {b for application, _ in people for b in application.branch_prefs}
    geo = {
        b.id: b.geo
        for b in (
            await session.scalars(select(Branch).where(Branch.id.in_({*wanted, row.branch_id})))
        ).all()
    }
    found: list[dict[str, Any]] = []
    for application, applicant in people:
        verdicts = {v["branch_id"]: v.get("result") for v in application.verdicts}
        if verdicts.get(row.branch_id) == "not_eligible" or "eligible" not in verdicts.values():
            continue
        chose = row.branch_id in application.branch_prefs
        away = [
            km
            for b in application.branch_prefs
            if (km := distance_km(geo.get(b), geo.get(row.branch_id))) is not None
        ]
        earliest = application.answers.get("earliest_start")
        facts = {
            "shift_suits": row.shift_key in application.shift_availability,
            "interviewed": application.interviewed_once,
            "chose_branch": chose,
            "distance_km": 0.0 if chose else min(away, default=None),
            "free_from": earliest,
            "free_in_time": not earliest or date.fromisoformat(earliest) <= row.start_date,
            "applied_at": application.applied_at.isoformat(),
        }
        found.append({"application": application, "applicant": applicant, "facts": facts})
    found.sort(key=lambda c: order(c["facts"]))
    return found[:limit]


async def _free_the_seat(session: AsyncSession, who: Access, row: Replacement) -> None:
    """The person who accepted did not start: asking somebody else frees their seat."""
    if row.seat_free:
        return
    opening = await get(session, Opening, row.opening_id, lock=True)
    opening.filled_count = max(0, opening.filled_count - 1)
    opening.version += 1
    row.seat_free = True
    now = clock.now()
    tasks = await session.scalars(
        select(Task).where(
            Task.ref == opening.id, Task.kind == "reopen_headcount", Task.status != "done"
        )
    )
    for task in tasks.all():
        if task.data.get("offer_id") == row.offer_id:
            task.status = "done"
            task.completed_by = who.user_id
            task.completed_at = now


async def ask(
    session: AsyncSession,
    who: Access,
    row: Replacement,
    *,
    application_ids: list[str],
    expected_count: int,
) -> list[ReplacementInvite]:
    """Send the question to the people a manager picked. Only a person can."""
    if not who.principal.is_human:
        raise human_required()
    if row.status != "open":
        raise invalid_transition(row.status, "asked")
    ids = list(dict.fromkeys(application_ids))
    if len(ids) != expected_count:
        raise Problem(409, "list-changed", "The list changed since it was reviewed", count=len(ids))
    opening = await get(session, Opening, row.opening_id)
    if _gap(opening, row) <= 0:
        raise Problem(409, "no-free-seat", "This branch has no free seat")
    known = {c["application"].id: c for c in await candidates(session, row, limit=10_000)}
    if missing := [i for i in ids if i not in known]:
        raise Problem(
            409, "list-changed", "The list changed since it was reviewed", not_available=missing
        )
    await _free_the_seat(session, who, row)
    settings = await config.effective(session, row.branch_id)
    # the answer time starts when the message can arrive, not in the middle of the night
    arrives = quiet_hours.next_allowed(clock.now(), settings.quiet)
    expires = arrives + timedelta(hours=settings.scheduling.replacement_answer_hours)
    requisition = await get(session, Requisition, opening.requisition_id)
    branch = await get(session, Branch, row.branch_id)
    shift = _shift(requisition, row.shift_key)
    until = local(expires)
    invites: list[ReplacementInvite] = []
    for application_id in ids:
        application = known[application_id]["application"]
        invite = ReplacementInvite(
            id=new_id("rpi"),
            tenant_id=row.tenant_id,
            replacement_id=row.id,
            application_id=application_id,
            facts=known[application_id]["facts"],
            invited_by=who.user_id,
            expires_at=expires,
        )
        session.add(invite)
        invites.append(invite)
        token = await tokens.issue(
            session,
            application,
            "replace",
            ref_id=invite.id,
            expires_at=expires + timedelta(days=2),
        )
        await messaging.queue(
            session,
            application=application,
            kind="replacement",
            variables={
                "role": requisition.title,
                "branch": branch.name,
                "shift": offers.shift_label(shift),
                "start": day_month(row.start_date),
                "deadline": f"{day_month(until.date())} ساعت {until:%H:%M}",
                "replace_url": scheduling.apply_url(f"/r/{token}"),
            },
            key=f"{invite.id}:replacement",
            ref_id=row.id,
            deadline=expires,
        )
    row.version += 1
    _audit(session, who, "replacement.asked", row, asked=len(invites))
    await session.flush()
    return invites


async def resolve(
    session: AsyncSession, resolved: tokens.Resolved, *, lock: bool = False
) -> tuple[Replacement, ReplacementInvite]:
    invite = await get(session, ReplacementInvite, resolved.ref_id or "")
    row = await get(session, Replacement, invite.replacement_id, lock=lock)
    if lock:
        await session.refresh(invite)
    return row, invite


def state_for(row: Replacement, invite: ReplacementInvite) -> str:
    """What the invited person sees: ``open``, ``yes``, ``no``, ``taken``, ``closed``, ``late``."""
    if invite.status == "yes" and row.taken_by == invite.application_id:
        return "yes"
    if invite.status == "no":
        return "no"
    if row.status == "filled":
        return "taken"
    if row.status == "closed":
        return "closed"
    return "late" if invite.expires_at <= clock.now() else "open"


async def public_view(
    session: AsyncSession, row: Replacement, invite: ReplacementInvite
) -> dict[str, Any]:
    opening = await get(session, Opening, row.opening_id)
    requisition = await get(session, Requisition, opening.requisition_id)
    branch = await get(session, Branch, row.branch_id)
    return {
        "state": state_for(row, invite),
        "role_title": requisition.title,
        "branch": {
            "name": branch.name,
            "address": branch.address_text,
            "map_url": branch.map_url,
        },
        "shift_label": offers.shift_label(_shift(requisition, row.shift_key)),
        "pay_display": offers.pay_display(requisition.pay),
        "start_date": row.start_date,
        "start_display": day_month(row.start_date),
        "expires_at": invite.expires_at,
    }


async def answer(
    session: AsyncSession,
    row: Replacement,
    invite: ReplacementInvite,
    application: Application,
    *,
    yes: bool,
) -> str:
    """The person's answer; ``row`` is locked, so two people cannot both take the seat."""
    state = state_for(row, invite)
    if state in ("yes", "no"):
        if (state == "yes") == yes:
            return state
        raise invalid_transition(state, "yes" if yes else "no")
    now = clock.now()
    if not yes:
        invite.status, invite.answered_at = "no", now
        return "no"
    if state != "open" or application.status not in ASKABLE:
        raise Problem(410, "seat-taken", "This seat is not free any more", state=state)
    invite.status, invite.answered_at = "yes", now
    row.status, row.taken_by, row.closed_at = "filled", application.id, now
    row.version += 1
    await messaging.cancel_pending(session, ref_id=row.id, kinds=["replacement"])
    session.info.setdefault("staff_notes", []).append(
        (
            "replacement_taken",
            await messaging.branch_staff(session, row.branch_id),
            {"replacement_id": row.id, "application_id": application.id},
        )
    )
    return "yes"


async def prepare_offer(session: AsyncSession, who: Access, row: Replacement) -> Offer:
    """A draft for the person who said yes; it is reviewed and sent like every other offer."""
    if row.taken_by is None or row.status != "filled":
        raise invalid_transition(row.status, "offer draft")
    application = await get(session, Application, row.taken_by, lock=True)
    if application.status in ("eligible", "waitlisted", "booked"):
        raise Problem(
            409,
            "interview-first",
            "This person was not interviewed yet",
            application_status=application.status,
        )
    tomorrow = clock.now().astimezone(TEHRAN).date() + timedelta(days=1)
    offer = await offers.draft(
        session,
        who,
        application=application,
        shift_key=row.shift_key,
        start_date=max(row.start_date, tomorrow),
        branch_id=row.branch_id,
    )
    row.new_offer_id = offer.id
    row.version += 1
    _audit(session, who, "replacement.offer_drafted", row, offer_id=offer.id)
    return offer


async def close(session: AsyncSession, who: Access, row: Replacement) -> None:
    if row.status == "closed":
        return
    row.status, row.closed_at = "closed", clock.now()
    row.version += 1
    await messaging.cancel_pending(session, ref_id=row.id, kinds=["replacement"])
    _audit(session, who, "replacement.closed", row)


async def reopen(session: AsyncSession, who: Access, row: Replacement) -> None:
    """The yes did not work out, or the search was closed too early: look again."""
    if row.status == "open":
        return
    if row.new_offer_id is not None:
        offer = await session.get(Offer, row.new_offer_id)
        if offer is not None and offer.status in ("draft", "sent", "accepted"):
            raise Problem(409, "conflict", "A live offer already exists", offer_id=offer.id)
    opening = await get(session, Opening, row.opening_id)
    if _gap(opening, row) <= 0:
        raise Problem(409, "no-free-seat", "This branch has no free seat")
    row.status, row.closed_at, row.taken_by, row.new_offer_id = "open", None, None, None
    row.version += 1
    _audit(session, who, "replacement.reopened", row)


def _person(applicant: Applicant) -> dict[str, str]:
    phone = cipher().decrypt(applicant.tenant_id, applicant.phone_enc)
    return {
        "first_name": applicant.name.split(" ")[0] if applicant.name else "",
        "phone_last4": phone[-4:],
    }


async def _counts(session: AsyncSession, ids: list[str]) -> dict[str, dict[str, int]]:
    rows = await session.execute(
        select(ReplacementInvite.replacement_id, ReplacementInvite.status, func.count())
        .where(ReplacementInvite.replacement_id.in_(ids))
        .group_by(ReplacementInvite.replacement_id, ReplacementInvite.status)
    )
    counts: dict[str, dict[str, int]] = {}
    for replacement_id, status, number in rows.all():
        counts.setdefault(replacement_id, {})[status] = int(number)
    return counts


async def listed(
    session: AsyncSession, who: Access, *, status: str | None = None
) -> list[dict[str, Any]]:
    stmt = (
        select(Replacement, Opening, Requisition, Branch)
        .join(Opening, Opening.id == Replacement.opening_id)
        .join(Requisition, Requisition.id == Opening.requisition_id)
        .join(Branch, Branch.id == Replacement.branch_id)
        .order_by(Replacement.start_date, Replacement.created_at)
        .limit(200)
    )
    scope = who.branches("branch_manager")
    if scope is not None:
        stmt = stmt.where(Replacement.branch_id.in_(scope))
    if status:
        stmt = stmt.where(Replacement.status == status)
    rows = (await session.execute(stmt)).all()
    counts = await _counts(session, [r.id for r, *_ in rows])
    return [
        {
            "id": row.id,
            "opening_id": opening.id,
            "requisition_id": requisition.id,
            "role_title": requisition.title,
            "branch": {"id": branch.id, "name": branch.name},
            "reason": row.reason,
            "shift_key": row.shift_key,
            "shift_label": offers.shift_label(_shift(requisition, row.shift_key)),
            "start_date": row.start_date,
            "status": row.status,
            "asked": sum(counts.get(row.id, {}).values()),
            "said_no": counts.get(row.id, {}).get("no", 0),
            "taken_by": row.taken_by,
            "new_offer_id": row.new_offer_id,
            "created_at": row.created_at,
            "version": row.version,
        }
        for row, opening, requisition, branch in rows
    ]


async def detail(session: AsyncSession, who: Access, row: Replacement) -> dict[str, Any]:
    head = next(r for r in await listed(session, who) if r["id"] == row.id)
    invites = (
        await session.execute(
            select(ReplacementInvite, Application, Applicant)
            .join(Application, Application.id == ReplacementInvite.application_id)
            .join(Applicant, Applicant.id == Application.applicant_id)
            .where(ReplacementInvite.replacement_id == row.id)
            .order_by(ReplacementInvite.created_at)
        )
    ).all()
    people = await candidates(session, row) if row.status == "open" else []
    settings = await config.effective(session, row.branch_id)
    return {
        **head,
        "answer_hours": settings.scheduling.replacement_answer_hours,
        "max_asked_at_once": MAX_ASKED,
        "invites": [
            {
                "application_id": application.id,
                "applicant": _person(applicant),
                "application_status": application.status,
                "facts": invite.facts,
                "state": state_for(row, invite),
                "expires_at": invite.expires_at,
                "answered_at": invite.answered_at,
            }
            for invite, application, applicant in invites
        ],
        "candidates": [
            {
                "application_id": c["application"].id,
                "applicant": _person(c["applicant"]),
                "application_status": c["application"].status,
                "facts": c["facts"],
            }
            for c in people
        ],
    }
