"""Slots, holds, bookings, the waitlist, check-in and no-shows — the booking engine (spec §3, §4
``fori-scheduler``; ADR 0010).

PostgreSQL is the source of truth. A hold locks the slot row (``SELECT … FOR UPDATE``) and counts
the live bookings (booked, confirmed, and holds that have not expired) against the effective
capacity, so 500 people racing for an 8-seat slot never get a ninth seat. One active booking per
application is also a partial unique index. Holds last ``hold_minutes`` (default 10); waitlist
offers hold a seat for ``waitlist_hold_minutes`` (default 30) and go FIFO per branch and slot kind.
"""

import base64
import hashlib
import hmac
from collections.abc import Iterable, Sequence
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from typing import Any

import structlog
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from fori_api import clock
from fori_api.db import SessionMaker, system_session, tenant_session
from fori_api.domain import calendar as holidays_domain
from fori_api.domain.capacity import (
    CapacityTemplate as PlanTemplate,
)
from fori_api.domain.capacity import (
    PlannedSlot,
    effective_capacity,
    overbook_factor,
    plan_slots,
)
from fori_api.domain.display import TEHRAN, slot_display
from fori_api.domain.shifts import fits_hours
from fori_api.domain.tokens import checkin_code, hash_token, new_token
from fori_api.errors import Problem
from fori_api.ids import new_id
from fori_api.models.candidates import Applicant, Application
from fori_api.models.hiring import Opening
from fori_api.models.org import Branch, BranchClosure, CapacityTemplate, HolidayCalendar
from fori_api.models.scheduling import Booking, Slot, WaitlistEntry
from fori_api.models.work import Task
from fori_api.platform import Platform
from fori_api.problems import invalid_transition
from fori_api.services import billing, config, installs, messaging, tokens
from fori_api.services.events import publish
from fori_api.services.lifecycle import set_status
from fori_api.settings import get_settings

log = structlog.get_logger()

ACTIVE = ("held", "booked", "confirmed")
UNDO_CHECK_IN = timedelta(hours=2)
FIX_NO_SHOW = timedelta(hours=48)


def apply_url(path: str) -> str:
    return f"{str(get_settings().apply_url).rstrip('/')}{path}"


# --- reading ------------------------------------------------------------------------------------


def _live(now: datetime) -> Any:
    return or_(
        Booking.status.in_(("booked", "confirmed")),
        and_(Booking.status == "held", Booking.hold_expires_at > now),
    )


async def live_count(session: AsyncSession, slot_id: str) -> int:
    count = await session.scalar(
        select(func.count())
        .select_from(Booking)
        .where(Booking.slot_id == slot_id, _live(clock.now()))
    )
    return int(count or 0)


async def counts(session: AsyncSession, slot_ids: Sequence[str]) -> dict[str, dict[str, int]]:
    """Per slot: live bookings, confirmed, attended (for lists and the MCP ``list_slots``)."""
    if not slot_ids:
        return {}
    now = clock.now()
    rows = (
        await session.execute(
            select(
                Booking.slot_id,
                func.count().filter(_live(now)),
                func.count().filter(Booking.status == "confirmed"),
                func.count().filter(Booking.status == "attended"),
                func.count().filter(Booking.status == "no_show"),
                func.count().filter(and_(_live(now), Booking.call_flag.is_(True))),
            )
            .where(Booking.slot_id.in_(list(slot_ids)))
            .group_by(Booking.slot_id)
        )
    ).all()
    result = {
        sid: {"booked": 0, "confirmed": 0, "attended": 0, "no_show": 0, "call": 0}
        for sid in slot_ids
    }
    for sid, live, confirmed, attended, no_show, call in rows:
        result[sid] = {
            "booked": int(live),
            "confirmed": int(confirmed),
            "attended": int(attended),
            "no_show": int(no_show),
            "call": int(call),
        }
    return result


def eligible_verdicts(verdicts: Sequence[dict[str, Any]]) -> list[str]:
    return [v["branch_id"] for v in verdicts if v.get("result") == "eligible"]


def eligible_branch_ids(application: Application) -> list[str]:
    return eligible_verdicts(application.verdicts)


def accepting_interviews() -> Any:
    """Paused ads still honor existing applications. Suspended ads cannot book."""
    return and_(Opening.status.in_(("open", "paused")), Opening.suspended.is_(False))


async def interview_branches(
    session: AsyncSession, application: Application, candidates: Iterable[str]
) -> list[str]:
    """Keep a saved assessment separate from the up-to-date state of the opening."""
    wanted = list(dict.fromkeys(candidates))
    if not wanted:
        return []
    active = set(
        await session.scalars(
            select(Opening.branch_id).where(
                Opening.tenant_id == application.tenant_id,
                Opening.requisition_id == application.requisition_id,
                Opening.branch_id.in_(wanted),
                accepting_interviews(),
            )
        )
    )
    return [branch for branch in wanted if branch in active]


async def free_slots(
    session: AsyncSession,
    *,
    branch_ids: Iterable[str],
    young_worker: bool,
    kind: str = "group_interview",
    cutoff_hours: int | None = None,
    limit: int = 12,
    exclude: Iterable[str] = (),
    days: int = 28,
) -> list[dict[str, Any]]:
    """Open slots with seats left, earliest first; night slots never shown to young workers."""
    now = clock.now()
    wanted = list(branch_ids)
    if not wanted or limit <= 0:
        return []
    live = (
        select(Booking.slot_id, func.count().label("n"))
        .where(_live(now))
        .group_by(Booking.slot_id)
        .subquery()
    )
    stmt = (
        select(Slot, Branch.name, func.coalesce(live.c.n, 0))
        .join(Branch, Branch.id == Slot.branch_id)
        .outerjoin(live, live.c.slot_id == Slot.id)
        .where(
            Slot.branch_id.in_(wanted),
            Slot.kind == kind,
            Slot.status == "open",
            Slot.starts_at < now + timedelta(days=days),
            Slot.effective_capacity > func.coalesce(live.c.n, 0),
        )
        .order_by(Slot.starts_at, Slot.id)
        .limit(limit)
    )
    # A previously resolved cutoff belongs to one branch. Never transfer its window
    # to a second branch when building an applicant's cross-branch choices.
    if cutoff_hours is not None and len(wanted) == 1:
        stmt = stmt.where(Slot.starts_at > now + timedelta(hours=cutoff_hours))
    else:
        cutoffs = await config.booking_cutoffs(session, wanted)
        stmt = stmt.where(
            or_(
                *[
                    and_(Slot.branch_id == branch, Slot.starts_at > now + timedelta(hours=hours))
                    for branch, hours in cutoffs.items()
                ]
            )
        )
    # Apply eligibility before LIMIT. A long stretch of night shifts or excluded slots
    # must not hide the first appointment this applicant can actually take.
    if young_worker:
        stmt = stmt.where(Slot.includes_night.is_(False))
    excluded = list(exclude)
    if excluded:
        stmt = stmt.where(Slot.id.not_in(excluded))
    out: list[dict[str, Any]] = []
    for slot, branch_name, live_n in (await session.execute(stmt)).all():
        out.append(
            slot_view(slot, branch_name=branch_name, seats_left=slot.effective_capacity - live_n)
        )
    return out


def slot_view(
    slot: Slot, *, branch_name: str | None = None, seats_left: int | None = None
) -> dict[str, Any]:
    view: dict[str, Any] = {
        "slot_id": slot.id,
        "branch_id": slot.branch_id,
        "kind": slot.kind,
        "starts_at": slot.starts_at,
        "duration_min": slot.duration_min,
        "display": slot_display(slot.starts_at),
    }
    if branch_name is not None:
        view["branch_name"] = branch_name
    if seats_left is not None:
        view["seats_left"] = max(0, seats_left)
    if slot.kind == "trial_shift":
        view["trial_pay"] = {"amount": slot.trial_pay or 0, "currency": "IRR"}
    return view


async def active_booking(session: AsyncSession, application_id: str) -> Booking | None:
    return await session.scalar(
        select(Booking).where(Booking.application_id == application_id, Booking.status.in_(ACTIVE))
    )


# --- holds and bookings -------------------------------------------------------------------------


async def _lock_slot(session: AsyncSession, slot_id: str) -> Slot:
    slot = await session.get(Slot, slot_id, with_for_update=True, populate_existing=True)
    if slot is None:
        raise Problem(404, "not-found", "Not found")
    return slot


async def _alternatives(
    session: AsyncSession, application: Application, applicant: Applicant, slot: Slot, cutoff: int
) -> list[dict[str, Any]]:
    branches = eligible_branch_ids(application) or [slot.branch_id]
    if slot.kind == "group_interview":
        branches = await interview_branches(session, application, branches)
    return await free_slots(
        session,
        branch_ids=branches,
        young_worker=applicant.legal_age_band == "young_worker",
        kind=slot.kind,
        cutoff_hours=cutoff if branches == [slot.branch_id] else None,
        limit=3,
        exclude=[slot.id],
    )


async def check_bookable(
    session: AsyncSession,
    *,
    application: Application,
    applicant: Applicant,
    slot: Slot,
    settings: config.Effective,
    for_trial: bool = False,
) -> None:
    validate_booking(
        status=application.status,
        branches=eligible_branch_ids(application),
        age_band=applicant.legal_age_band,
        slot=slot,
        settings=settings,
        for_trial=for_trial,
    )


def validate_booking(
    *,
    status: str,
    branches: Sequence[str],
    age_band: str,
    slot: Slot,
    settings: config.Effective,
    for_trial: bool = False,
) -> None:
    """Shared eligibility rules for a booking and a possible full-slot refusal."""
    now = clock.now()
    if slot.status != "open":
        raise Problem(410, "opening-closed", "This slot is not open", slot_id=slot.id)
    if slot.starts_at - timedelta(hours=settings.booking_cutoff_hours) <= now:
        raise Problem(
            422,
            "reschedule-limit-reached",
            "Booking cut-off passed",
            f"Bookings close {settings.booking_cutoff_hours} hours before the slot",
        )
    if slot.kind == "trial_shift":
        if not for_trial and status != "trial":
            raise Problem(422, "not-eligible", "Trial shifts follow a trial decision")
    elif slot.branch_id not in branches:
        raise Problem(422, "not-eligible", "Not eligible for this branch", branch_id=slot.branch_id)
    if slot.includes_night and age_band == "young_worker":
        raise Problem(
            422,
            "not-eligible",
            "Night hours are not allowed under 18",
            "این وقت ساعت شب دارد و برای زیر ۱۸ سال مجاز نیست.",
        )


def full_slot(slot: Slot, alternatives: list[dict[str, Any]]) -> Problem:
    return Problem(
        409,
        "slot-full",
        "This slot is full",
        f"همه‌ی جاهای {slot_display(slot.starts_at)} رزرو شده است.",
        alternatives=alternatives,
        waitlist_available=True,
    )


async def hold(
    session: AsyncSession,
    *,
    application: Application,
    applicant: Applicant,
    slot_id: str,
    settings: config.Effective,
    minutes: int | None = None,
    via_waitlist: bool = False,
    for_trial: bool = False,
) -> tuple[Booking, str]:
    """Hold one seat atomically; returns the held booking and its one-time hold token."""
    now = clock.now()
    slot = await _lock_slot(session, slot_id)
    await check_bookable(
        session,
        application=application,
        applicant=applicant,
        slot=slot,
        settings=settings,
        for_trial=for_trial,
    )
    current = await active_booking(session, application.id)
    if current is not None:
        if current.status == "held":
            await _release(
                session, current, "rescheduled" if current.slot_id != slot_id else "candidate"
            )
        else:
            raise Problem(
                409,
                "active-booking-exists",
                "An active booking already exists",
                booking_id=current.id,
            )
    live = await live_count(session, slot.id)
    if live >= slot.effective_capacity:
        alternatives = await _alternatives(
            session, application, applicant, slot, settings.booking_cutoff_hours
        )
        raise full_slot(slot, alternatives)
    booking, token = create_hold(
        session,
        slot=slot,
        application_id=application.id,
        expires_at=now + timedelta(minutes=minutes or settings.scheduling.hold_minutes),
        via_waitlist=via_waitlist,
    )
    slot.booked_count = live + 1
    await session.flush()
    return booking, token


def create_hold(
    session: AsyncSession,
    *,
    slot: Slot,
    application_id: str,
    expires_at: datetime,
    via_waitlist: bool = False,
) -> tuple[Booking, str]:
    """Create one seat under the caller's slot and application row locks."""
    token = f"hld_{new_token()}"
    booking = Booking(
        id=new_id("bkg"),
        tenant_id=slot.tenant_id,
        slot_id=slot.id,
        application_id=application_id,
        status="held",
        hold_expires_at=expires_at,
        hold_token_hash=hash_token(token),
        via_waitlist=via_waitlist,
    )
    session.add(booking)
    return booking, token


async def _release(session: AsyncSession, booking: Booking, reason: str) -> None:
    booking.status = "cancelled"
    booking.cancel_reason = reason
    slot = await session.get(Slot, booking.slot_id)
    if slot is not None:
        await session.flush()
        slot.booked_count = await live_count(session, slot.id)


async def find_hold(session: AsyncSession, application: Application, hold_token: str) -> Booking:
    booking = await session.scalar(
        select(Booking)
        .where(
            Booking.application_id == application.id,
            Booking.hold_token_hash == hash_token(hold_token),
        )
        .with_for_update()
    )
    if booking is None:
        raise Problem(404, "token-invalid", "Invalid or expired link")
    return booking


async def confirm(
    session: AsyncSession,
    platform: Platform,
    *,
    application: Application,
    applicant: Applicant,
    booking: Booking,
    settings: config.Effective,
    rebooked_from: str | None = None,
) -> dict[str, Any]:
    """Turn a hold into a booking: code, links, reminders and events."""
    now = clock.now()
    if booking.status in ("booked", "confirmed"):
        return await booking_view(session, booking, application)
    if booking.status != "held":
        raise invalid_transition(booking.status, "booked")
    if booking.hold_expires_at is not None and booking.hold_expires_at <= now:
        await _release(session, booking, "hold_expired")
        raise Problem(410, "hold-expired", "The hold has expired")
    slot = await session.get(Slot, booking.slot_id)
    branch = await session.get(Branch, slot.branch_id) if slot else None
    if slot is None or branch is None:
        raise Problem(404, "not-found", "Not found")
    code = checkin_code()
    booking.status = "booked"
    booking.booked_at = now
    booking.hold_expires_at = None
    booking.hold_token_hash = None
    booking.checkin_code_hash = hash_token(f"{booking.id}:{code}")
    booking.rebooked_from = rebooked_from
    if slot.kind == "group_interview":
        if application.status == "booked" and application.rebook_allowed:
            application.rebook_allowed = False
        await set_status(session, application, "booked")
    await _leave_waitlists(session, application.id, "booked")
    confirm_token = await tokens.issue(
        session,
        application,
        "confirm",
        ref_id=booking.id,
        expires_at=slot.starts_at + timedelta(minutes=slot.duration_min),
    )
    portal_token = await tokens.issue(session, application, "portal")
    links = {
        "portal": apply_url(f"/me/{portal_token}"),
        "confirm": apply_url(f"/c/{confirm_token}"),
    }
    variables = {
        "when": slot_display(slot.starts_at, with_year=True),
        "branch": branch.name,
        "map_url": branch.map_url or branch.address_text,
        "code": code,
        "confirm_url": links["confirm"],
    }
    await messaging.queue(
        session,
        application=application,
        kind="booked",
        variables=variables,
        key=f"{booking.id}:booked",
        ref_id=booking.id,
    )
    await _plan_reminders(
        session, application, booking, slot, branch, links["confirm"], confirm_token, settings
    )
    publish(
        session,
        "fori.interview.booked",
        tenant_id=application.tenant_id,
        booking_id=booking.id,
        application_id=application.id,
        slot_id=slot.id,
        branch_id=slot.branch_id,
        kind=slot.kind,
        starts_at=slot.starts_at,
        rebooked_from=rebooked_from,
    )
    view = await booking_view(session, booking, application, slot=slot, branch=branch)
    bots = messaging.bot_channels(applicant)
    view.update(
        checkin_code=code,
        links=links,
        notifications={
            "sms": "stopped" if "sms" in (applicant.stopped_channels or []) else "queued",
            "bale": "queued" if any(b["channel"] == "bale" for b in bots) else "not_started",
        },
    )
    return view


async def _plan_reminders(
    session: AsyncSession,
    application: Application,
    booking: Booking,
    slot: Slot,
    branch: Branch,
    confirm_url: str,
    confirm_token: str,
    settings: config.Effective,
) -> None:
    now = clock.now()
    when = slot_display(slot.starts_at)
    if settings.scheduling.confirm_24h and slot.starts_at - timedelta(hours=24) > now + timedelta(
        minutes=30
    ):
        booking.confirmation_asked_at = slot.starts_at - timedelta(hours=24)
        await messaging.queue(
            session,
            application=application,
            kind="confirm_24h",
            variables={"when": when, "branch": branch.name, "confirm_url": confirm_url},
            key=f"{booking.id}:confirm_24h",
            ref_id=booking.id,
            due_at=slot.starts_at - timedelta(hours=24),
            deadline=slot.starts_at - timedelta(hours=2),
            buttons=[
                [
                    {"text": "می‌آیم", "data": f"c:{confirm_token}:coming"},
                    {"text": "جابه‌جا کن", "data": f"c:{confirm_token}:reschedule"},
                    {"text": "نمی‌آیم", "data": f"c:{confirm_token}:not_coming"},
                ]
            ],
        )
    if settings.scheduling.reminder_2h and slot.starts_at - timedelta(hours=2) > now + timedelta(
        minutes=10
    ):
        await messaging.queue(
            session,
            application=application,
            kind="reminder_2h",
            variables={"when": when, "branch": branch.name, "map_url": branch.map_url or ""},
            key=f"{booking.id}:reminder_2h",
            ref_id=booking.id,
            due_at=slot.starts_at - timedelta(hours=2),
            deadline=slot.starts_at,
        )


async def booking_view(
    session: AsyncSession,
    booking: Booking,
    application: Application,
    *,
    slot: Slot | None = None,
    branch: Branch | None = None,
) -> dict[str, Any]:
    slot = slot or await session.get(Slot, booking.slot_id)
    if slot is None:
        raise Problem(404, "not-found", "Not found")
    branch = branch or await session.get(Branch, slot.branch_id)
    settings = await config.effective(session, slot.branch_id)
    limit = settings.scheduling.reschedule_limit
    if slot.starts_at - timedelta(hours=settings.booking_cutoff_hours) <= clock.now():
        limit = 0
    view: dict[str, Any] = {
        "booking_id": booking.id,
        "status": booking.status,
        "slot": {**slot_view(slot), "display": slot_display(slot.starts_at, with_year=True)},
        "branch": {
            "id": branch.id if branch else slot.branch_id,
            "name": branch.name if branch else "",
            "address_text": branch.address_text if branch else "",
            "map_url": branch.map_url if branch else None,
        },
        "reschedules_left": max(0, limit - application.reschedules_used),
        "hold_expires_at": booking.hold_expires_at,
        "confirmation": booking.confirmation_answer,
        "proposed_slot_id": booking.proposed_slot_id,
    }
    return view


async def book_now(
    session: AsyncSession,
    platform: Platform,
    *,
    application: Application,
    applicant: Applicant,
    slot_id: str,
    settings: config.Effective,
    rebooked_from: str | None = None,
    for_trial: bool = False,
) -> dict[str, Any]:
    booking, _ = await hold(
        session,
        application=application,
        applicant=applicant,
        slot_id=slot_id,
        settings=settings,
        for_trial=for_trial,
    )
    return await confirm(
        session,
        platform,
        application=application,
        applicant=applicant,
        booking=booking,
        settings=settings,
        rebooked_from=rebooked_from,
    )


async def cancel(
    session: AsyncSession,
    *,
    booking: Booking,
    application: Application,
    reason: str,
    offer_seat: bool = True,
) -> None:
    """Cancel an active booking, drop its reminders, free the seat for the waitlist."""
    if booking.status not in ACTIVE:
        raise invalid_transition(booking.status, "cancelled")
    was_live = booking.status in ("booked", "confirmed")
    await _release(session, booking, reason)
    await messaging.cancel_pending(session, ref_id=booking.id)
    slot = await session.get(Slot, booking.slot_id)
    if slot is None:
        return
    if was_live and slot.kind == "group_interview" and application.status == "booked":
        await set_status(session, application, "eligible")
    if was_live and slot.starts_at - clock.now() < timedelta(hours=24):
        staff = await messaging.branch_staff(session, slot.branch_id, region=False)
        session.info.setdefault("staff_notes", []).append(
            ("booking_cancelled_late", staff, {"slot_id": slot.id, "booking_id": booking.id})
        )
    if offer_seat and was_live:
        session.info.setdefault("freed_slots", []).append(slot.id)


async def reschedule(
    session: AsyncSession,
    platform: Platform,
    *,
    booking: Booking,
    application: Application,
    applicant: Applicant,
    slot_id: str,
    settings: config.Effective,
    by_branch: bool = False,
) -> dict[str, Any]:
    now = clock.now()
    old = await session.get(Slot, booking.slot_id)
    if booking.status not in ("booked", "confirmed") or old is None:
        raise invalid_transition(booking.status, "rescheduled")
    if slot_id == booking.slot_id:
        return await booking_view(session, booking, application)
    limit = settings.scheduling.reschedule_limit
    if not by_branch and application.reschedules_used >= limit:
        raise Problem(422, "reschedule-limit-reached", "Reschedule limit reached", max=limit)
    if not by_branch:
        # The existing booking's deadline controls release. book_now checks the new
        # branch separately, with the destination settings supplied by the portal.
        current = await config.booking_cutoffs(session, [old.branch_id])
        if old.starts_at - timedelta(hours=current[old.branch_id]) <= now:
            raise Problem(422, "reschedule-limit-reached", "Booking cut-off passed")
    await cancel(session, booking=booking, application=application, reason="rescheduled")
    view = await book_now(
        session,
        platform,
        application=application,
        applicant=applicant,
        slot_id=slot_id,
        settings=settings,
        rebooked_from=booking.id,
        for_trial=old.kind == "trial_shift",
    )
    if not by_branch:
        application.reschedules_used += 1
    view["reschedules_left"] = max(0, limit - application.reschedules_used)
    return view


async def answer_confirmation(
    session: AsyncSession,
    *,
    booking: Booking,
    application: Application,
    answer: str,
) -> None:
    """The 24-hour check: coming → confirmed; not coming → cancelled and the seat freed."""
    booking.confirmation_answer = answer
    if answer == "coming":
        if booking.status == "booked":
            booking.status = "confirmed"
    elif answer == "not_coming":
        await cancel(
            session, booking=booking, application=application, reason="declined_confirmation"
        )


# --- check-in and no-shows ----------------------------------------------------------------------


def qr_token(booking_id: str, day: date) -> str:
    """Signed, single-use QR content on the applicant's phone; valid until the end of the day."""
    mac = hmac.new(
        get_settings().secret_bytes,
        f"checkin:{booking_id}:{day.isoformat()}".encode(),
        hashlib.sha256,
    ).digest()
    return f"{booking_id}.{base64.urlsafe_b64encode(mac[:12]).decode().rstrip('=')}"


def verify_qr(token: str, today: date) -> str | None:
    booking_id, _, _ = token.partition(".")
    # compared as bytes: a token with non-ASCII characters in it is simply not a valid one
    valid = hmac.compare_digest(qr_token(booking_id, today).encode(), token.encode())
    return booking_id if valid else None


async def check_in(
    session: AsyncSession,
    *,
    booking: Booking,
    method: str,
    settings: config.Effective,
    at: datetime | None = None,
) -> bool:
    """Mark attendance; returns False if it was already recorded (offline duplicates)."""
    if booking.status == "attended":
        return False
    if booking.status not in ("booked", "confirmed", "no_show"):
        raise invalid_transition(booking.status, "attended")
    if (
        booking.status == "no_show"
        and (booking.no_show_at or clock.now()) + FIX_NO_SHOW < clock.now()
    ):
        raise Problem(409, "undo-window-passed", "The 48-hour fix window has passed")
    slot = await session.get(Slot, booking.slot_id)
    if slot is None:
        raise Problem(404, "not-found", "Not found")
    moment = at or clock.now()
    booking.status = "attended"
    booking.checked_in_at = moment
    booking.checkin_method = method
    booking.late = moment > slot.starts_at + timedelta(minutes=1)
    booking.call_flag = False
    await messaging.cancel_pending(session, ref_id=booking.id)
    application = await session.get(Application, booking.application_id, with_for_update=True)
    if (
        application is not None
        and slot.kind == "group_interview"
        and application.status == "booked"
    ):
        await set_status(session, application, "interviewed")
    return True


async def undo_check_in(session: AsyncSession, *, booking: Booking) -> None:
    if booking.status != "attended" or booking.checked_in_at is None:
        raise invalid_transition(booking.status, "booked")
    if clock.now() - booking.checked_in_at > UNDO_CHECK_IN:
        raise Problem(409, "undo-window-passed", "The 2-hour undo window has passed")
    booking.status = "booked"
    booking.checked_in_at = None
    booking.checkin_method = None
    booking.late = False
    application = await session.get(Application, booking.application_id, with_for_update=True)
    if application is not None and application.status == "interviewed":
        decided = await _decided_after(session, application.id, booking)
        if not decided:
            application.status = "booked"
            application.status_changed_at = clock.now()


async def _decided_after(session: AsyncSession, application_id: str, booking: Booking) -> bool:
    from fori_api.models.decisions import Decision

    found = await session.scalar(
        select(Decision.id).where(
            Decision.application_id == application_id, Decision.undone_at.is_(None)
        )
    )
    return found is not None


async def mark_no_show(
    session: AsyncSession, *, booking: Booking, application: Application
) -> None:
    if booking.status not in ("booked", "confirmed"):
        raise invalid_transition(booking.status, "no_show")
    booking.status = "no_show"
    booking.no_show_at = clock.now()
    application.rebook_allowed = True
    await messaging.cancel_pending(session, ref_id=booking.id)
    portal = await tokens.issue(session, application, "portal")
    await messaging.queue(
        session,
        application=application,
        kind="no_show",
        variables={"portal_url": apply_url(f"/me/{portal}")},
        key=f"{booking.id}:no_show",
        ref_id=booking.id,
    )


# --- waitlist -----------------------------------------------------------------------------------


async def join_waitlist(
    session: AsyncSession,
    *,
    application: Application,
    branch_id: str,
    kind: str = "group_interview",
) -> WaitlistEntry:
    existing = await session.scalar(
        select(WaitlistEntry).where(
            WaitlistEntry.application_id == application.id,
            WaitlistEntry.branch_id == branch_id,
            WaitlistEntry.kind == kind,
        )
    )
    if existing is not None:
        if existing.status in ("left", "booked", "removed"):
            existing.status = "waiting"
            existing.unanswered_offers = 0
            existing.left_reason = None
        return existing
    entry = WaitlistEntry(
        id=new_id("wle"),
        tenant_id=application.tenant_id,
        branch_id=branch_id,
        kind=kind,
        application_id=application.id,
        status="waiting",
    )
    session.add(entry)
    if application.status in ("eligible", "not_eligible"):
        await set_status(session, application, "waitlisted")
    await session.flush()
    return entry


async def _leave_waitlists(session: AsyncSession, application_id: str, reason: str) -> None:
    rows = await session.scalars(
        select(WaitlistEntry).where(
            WaitlistEntry.application_id == application_id,
            WaitlistEntry.status.in_(("waiting", "offered")),
        )
    )
    for entry in rows.all():
        entry.status = "booked" if reason == "booked" else "removed"
        entry.left_reason = reason


async def offer_seat(
    session: AsyncSession, platform: Platform, slot_id: str
) -> WaitlistEntry | None:
    """Offer one freed seat of ``slot_id`` to the first waiting person (FIFO, never reordered)."""
    now = clock.now()
    slot = await session.get(Slot, slot_id)
    if slot is None or slot.status != "open":
        return None
    settings = await config.effective(session, slot.branch_id)
    if slot.starts_at - timedelta(hours=settings.booking_cutoff_hours) <= now:
        return None
    from fori_api.domain.quiet_hours import in_quiet_hours

    if in_quiet_hours(now, settings.quiet):
        return None  # the waitlist job offers it in the morning
    waiting = select(WaitlistEntry).where(
        WaitlistEntry.branch_id == slot.branch_id,
        WaitlistEntry.kind == slot.kind,
        WaitlistEntry.status == "waiting",
    )
    if slot.kind == "group_interview":
        # A branch's calendar serves multiple requisitions. Skip filled openings
        # before limiting the FIFO window, so they cannot block other applicants.
        waiting = waiting.where(
            select(Application.id)
            .join(Opening, Opening.requisition_id == Application.requisition_id)
            .where(
                Application.id == WaitlistEntry.application_id,
                Application.tenant_id == slot.tenant_id,
                Opening.tenant_id == slot.tenant_id,
                Opening.branch_id == slot.branch_id,
                accepting_interviews(),
            )
            .exists()
        )
    candidates = (
        await session.scalars(
            waiting.order_by(WaitlistEntry.position).with_for_update(skip_locked=True).limit(20)
        )
    ).all()
    for entry in candidates:
        application = await session.get(Application, entry.application_id)
        applicant = await session.get(Applicant, application.applicant_id) if application else None
        if (
            application is None
            or applicant is None
            or application.status in ("hired", "rejected", "withdrawn")
        ):
            entry.status = "removed"
            entry.left_reason = "not_active"
            continue
        if slot.id in (entry.declined_slot_ids or []):
            continue
        if slot.includes_night and applicant.legal_age_band == "young_worker":
            continue
        if slot.kind == "group_interview" and slot.branch_id not in eligible_branch_ids(
            application
        ):
            continue
        if await active_booking(session, application.id) is not None:
            continue
        try:
            booking, _ = await hold(
                session,
                application=application,
                applicant=applicant,
                slot_id=slot.id,
                settings=settings,
                minutes=settings.scheduling.waitlist_hold_minutes,
                via_waitlist=True,
            )
        except Problem as exc:
            if exc.slug == "slot-full":
                return None
            continue
        entry.status = "offered"
        entry.offered_booking_id = booking.id
        entry.offer_expires_at = booking.hold_expires_at
        token = await tokens.issue(
            session, application, "waitlist", ref_id=entry.id, expires_at=booking.hold_expires_at
        )
        branch = await session.get(Branch, slot.branch_id)
        await messaging.queue(
            session,
            application=application,
            kind="waitlist_offer",
            variables={
                "when": slot_display(slot.starts_at),
                "branch": branch.name if branch else "",
                "waitlist_url": apply_url(f"/w/{token}"),
            },
            key=f"{booking.id}:waitlist_offer",
            ref_id=booking.id,
            deadline=booking.hold_expires_at,
            buttons=[
                [
                    {"text": "قبول می‌کنم", "data": f"w:{token}:accept"},
                    {"text": "نه، ممنون", "data": f"w:{token}:decline"},
                ]
            ],
        )
        return entry
    return None


async def answer_waitlist(
    session: AsyncSession,
    platform: Platform,
    *,
    entry: WaitlistEntry,
    application: Application,
    applicant: Applicant,
    accept: bool,
) -> dict[str, Any]:
    if entry.status != "offered" or entry.offered_booking_id is None:
        raise Problem(410, "hold-expired", "The offer is no longer open")
    booking = await session.get(Booking, entry.offered_booking_id, with_for_update=True)
    if booking is None:
        raise Problem(410, "hold-expired", "The offer is no longer open")
    if not accept:
        if booking.status == "held":
            await _release(session, booking, "candidate")
        entry.status = "waiting"
        entry.offered_booking_id = None
        entry.declined_slot_ids = [*(entry.declined_slot_ids or []), booking.slot_id]
        session.info.setdefault("freed_slots", []).append(booking.slot_id)
        return {"status": "declined"}
    settings = await config.effective(session, entry.branch_id)
    view = await confirm(
        session,
        platform,
        application=application,
        applicant=applicant,
        booking=booking,
        settings=settings,
    )
    entry.status = "booked"
    return view


async def after_commit_offers(session: AsyncSession, platform: Platform) -> None:
    """Offer seats freed in this transaction to the waitlist (call before commit)."""
    for slot_id in dict.fromkeys(session.info.pop("freed_slots", [])):
        await offer_seat(session, platform, slot_id)


async def flush_staff_notes(session: AsyncSession, platform: Platform, tenant_id: str) -> None:
    for template, users, data in session.info.pop("staff_notes", []):
        await messaging.notify_staff(
            platform, tenant_id=tenant_id, user_ids=users, template=template, data=data
        )


# --- background sweeps (fori-scheduler) ---------------------------------------------------------


async def _tenants_with(sessionmaker: SessionMaker, stmt: Any) -> list[tuple[str, str]]:
    async with system_session(sessionmaker) as session:
        return [(str(a), str(b)) for a, b in (await session.execute(stmt)).all()]


async def expire_holds(sessionmaker: SessionMaker, platform: Platform) -> int:
    """Release expired holds (every 30 s); expired waitlist offers count as unanswered."""
    now = clock.now()
    rows = await _tenants_with(
        sessionmaker,
        select(Booking.id, Booking.tenant_id)
        .where(
            Booking.status == "held",
            Booking.hold_expires_at <= now,
            installs.serving(Booking.tenant_id),
        )
        .limit(500),
    )
    released = 0
    for booking_id, tenant_id in rows:
        async with tenant_session(sessionmaker, tenant_id) as session:
            booking = await session.scalar(
                select(Booking)
                .where(Booking.id == booking_id, Booking.status == "held")
                .with_for_update(skip_locked=True)
            )
            if booking is None:
                continue
            await _release(session, booking, "hold_expired")
            released += 1
            if booking.via_waitlist:
                entry = await session.scalar(
                    select(WaitlistEntry).where(WaitlistEntry.offered_booking_id == booking.id)
                )
                if entry is not None:
                    await _unanswered(session, entry, booking.slot_id)
            await offer_seat(session, platform, booking.slot_id)
    return released


async def _unanswered(session: AsyncSession, entry: WaitlistEntry, slot_id: str) -> None:
    entry.unanswered_offers += 1
    entry.offered_booking_id = None
    entry.declined_slot_ids = [*(entry.declined_slot_ids or []), slot_id]
    if entry.unanswered_offers < 3:
        entry.status = "waiting"
        return
    entry.status = "left"
    entry.left_reason = "unanswered"
    application = await session.get(Application, entry.application_id)
    branch = await session.get(Branch, entry.branch_id)
    if application is None:
        return
    if application.status == "waitlisted":
        await set_status(session, application, "eligible")
    portal = await tokens.issue(session, application, "portal")
    await messaging.queue(
        session,
        application=application,
        kind="waitlist_left",
        variables={
            "branch": branch.name if branch else "",
            "portal_url": apply_url(f"/me/{portal}"),
        },
        key=f"{entry.id}:left:{entry.unanswered_offers}",
        ref_id=entry.id,
    )


async def offer_waiting_seats(sessionmaker: SessionMaker, platform: Platform) -> int:
    """Every minute: seats free in slots that have people waiting for that branch and kind."""
    now = clock.now()
    rows = await _tenants_with(
        sessionmaker,
        select(Slot.id, Slot.tenant_id)
        .join(
            WaitlistEntry,
            and_(
                WaitlistEntry.branch_id == Slot.branch_id,
                WaitlistEntry.kind == Slot.kind,
                WaitlistEntry.status == "waiting",
            ),
        )
        .where(
            Slot.status == "open",
            Slot.starts_at > now + timedelta(hours=2),
            Slot.starts_at < now + timedelta(days=14),
            installs.serving(Slot.tenant_id),
        )
        .distinct()
        .limit(200),
    )
    offered = 0
    for slot_id, tenant_id in rows:
        async with tenant_session(sessionmaker, tenant_id) as session:
            slot = await session.get(Slot, slot_id, with_for_update=True)
            if slot is None:
                continue
            while await live_count(session, slot.id) < slot.effective_capacity:
                entry = await offer_seat(session, platform, slot.id)
                if entry is None:
                    break
                offered += 1
    return offered


async def mark_no_shows(sessionmaker: SessionMaker) -> int:
    """Bookings without attendance ``no_show_after_hours`` after the slot ended (default 3 h)."""
    now = clock.now()
    rows = await _tenants_with(
        sessionmaker,
        select(Booking.id, Booking.tenant_id)
        .join(Slot, Slot.id == Booking.slot_id)
        .where(
            Booking.status.in_(("booked", "confirmed")),
            Slot.starts_at + func.make_interval(0, 0, 0, 0, 0, Slot.duration_min) < now,
            installs.serving(Booking.tenant_id),
        )
        .limit(500),
    )
    marked = 0
    for booking_id, tenant_id in rows:
        async with tenant_session(sessionmaker, tenant_id) as session:
            booking = await session.get(Booking, booking_id, with_for_update=True)
            if booking is None or booking.status not in ("booked", "confirmed"):
                continue
            slot = await session.get(Slot, booking.slot_id)
            settings = await config.effective(session, slot.branch_id if slot else None)
            if slot is None:
                continue
            ends = slot.starts_at + timedelta(minutes=slot.duration_min)
            if ends + timedelta(hours=settings.scheduling.no_show_after_hours) > now:
                continue
            application = await session.get(Application, booking.application_id)
            if application is None:
                continue
            await mark_no_show(session, booking=booking, application=application)
            marked += 1
    return marked


# --- slot generation and capacity ---------------------------------------------------------------


async def official_holidays(session: AsyncSession, start: date, end: date) -> set[date]:
    days = holidays_domain.holiday_dates(start, end)
    overrides = (await session.scalars(select(HolidayCalendar))).all()
    if overrides:
        from fori_common.jalali import to_jalali

        years = {to_jalali(start).year, to_jalali(end).year}
        for row in overrides:
            if row.jalali_year in years:
                days = {d for d in days if to_jalali(d).year != row.jalali_year}
                days |= {date.fromisoformat(item["date"]) for item in row.days}
    return {d for d in days if start <= d <= end}


async def attendance_factor(session: AsyncSession, branch_id: str, cap: float) -> float:
    """Slot-level overbooking from the branch's 30-day attendance rate (never per person)."""
    since = clock.now() - timedelta(days=30)
    attended, total = (
        await session.execute(
            select(
                func.count().filter(Booking.status == "attended"),
                func.count(),
            )
            .join(Slot, Slot.id == Booking.slot_id)
            .where(
                Slot.branch_id == branch_id,
                Slot.starts_at >= since,
                Slot.starts_at < clock.now(),
                Booking.status.in_(("attended", "no_show")),
            )
        )
    ).one()
    rate = (attended / total) if total else None
    return overbook_factor(rate, int(total), cap)


async def generate(
    session: AsyncSession,
    platform: Platform,
    *,
    tenant_id: str,
    branch_ids: Sequence[str],
    today: date | None = None,
    horizon_days: int | None = None,
    dry_run: bool = False,
    strict: bool = False,
) -> list[PlannedSlot]:
    """Create the missing slots of the rolling horizon from the branches' capacity templates."""
    start = today or clock.now().astimezone(TEHRAN).date()
    settings = await config.effective(session)
    horizon = horizon_days or settings.scheduling.slot_horizon_days
    end = start + timedelta(days=horizon)
    branches = (
        await session.scalars(
            select(Branch).where(Branch.id.in_(list(branch_ids)), Branch.status == "active")
        )
    ).all()
    if not branches:
        return []
    holidays = await official_holidays(session, start, end)
    planned_all: list[PlannedSlot] = []
    for branch in branches:
        branch_settings = await config.effective(session, branch.id)
        templates = (
            await session.scalars(
                select(CapacityTemplate).where(
                    CapacityTemplate.branch_id == branch.id, CapacityTemplate.active.is_(True)
                )
            )
        ).all()
        if not templates:
            continue
        closures = (
            await session.scalars(
                select(BranchClosure).where(
                    or_(BranchClosure.branch_id == branch.id, BranchClosure.branch_id.is_(None)),
                    BranchClosure.day >= start,
                    BranchClosure.day <= end,
                )
            )
        ).all()
        closed = {c.day for c in closures if c.kind == "closure"}
        reduced = {c.day: (c.start, c.end) for c in closures if c.kind == "reduced_hours"}
        existing = (
            await session.execute(
                select(Slot.branch_id, Slot.starts_at).where(
                    Slot.branch_id == branch.id,
                    Slot.starts_at >= datetime.combine(start, time(0), TEHRAN),
                )
            )
        ).all()
        factor = await attendance_factor(session, branch.id, branch_settings.overbook_cap)
        caps = {t.id: t.overbook_cap for t in templates}
        planned = plan_slots(
            [
                PlanTemplate(
                    id=t.id,
                    branch_id=t.branch_id,
                    kind=t.kind,  # type: ignore[arg-type]
                    weekdays=tuple(t.weekdays),
                    start=t.start,
                    duration_min=t.duration_min,
                    capacity=t.capacity,
                    host_user_ids=tuple(t.host_user_ids),
                    trial_pay=t.trial_pay,
                )
                for t in templates
            ],
            today=start,
            horizon_days=horizon,
            holidays=holidays,
            closures=closed,
            existing=[(b, s) for b, s in existing],
            factors={branch.id: factor},
            interviews_on_holidays=branch_settings.branch.interviews_on_holidays
            or branch.interviews_on_holidays,
        )
        kept: list[PlannedSlot] = []
        for item in planned:
            local = item.starts_at.astimezone(TEHRAN)
            window = reduced.get(local.date())
            if (
                window
                and window[0]
                and window[1]
                and not fits_hours(local, item.duration_min, window[0], window[1])
            ):
                continue
            cap = caps.get(item.template_id)
            if cap is not None and item.effective_capacity > effective_capacity(item.capacity, cap):
                item = replace(item, effective_capacity=effective_capacity(item.capacity, cap))
            kept.append(item)
        if kept and not dry_run:
            try:
                await billing.ensure_active_branch(session, platform, tenant_id, branch.id)
            except Problem:
                if strict:
                    raise
                log.warning("slots_skipped_plan_limit", branch_id=branch.id)
                continue
            for item in kept:
                session.add(
                    Slot(
                        id=new_id("slt"),
                        tenant_id=tenant_id,
                        branch_id=item.branch_id,
                        kind=item.kind,
                        starts_at=item.starts_at,
                        duration_min=item.duration_min,
                        capacity=item.capacity,
                        effective_capacity=item.effective_capacity,
                        host_user_ids=list(item.host_user_ids),
                        trial_pay=item.trial_pay,
                        status="open",
                        source="template",
                        template_id=item.template_id,
                        includes_night=item.includes_night,
                    )
                )
        planned_all.extend(kept)
    if not dry_run:
        await session.flush()
    return planned_all


async def retire_template_slots(session: AsyncSession, branch_id: str) -> int:
    """After a capacity template change: future template slots with no booking go away."""
    now = clock.now()
    used = select(Booking.slot_id).distinct()
    future = (
        await session.scalars(
            select(Slot).where(
                Slot.branch_id == branch_id,
                Slot.source == "template",
                Slot.status == "open",
                Slot.starts_at > now,
                Slot.id.not_in(used),
            )
        )
    ).all()
    for slot in future:
        await session.delete(slot)
    await session.flush()
    return len(future)


async def cancel_slot(session: AsyncSession, platform: Platform, *, slot: Slot, reason: str) -> int:
    """Branch cancels a slot: every booker is told, with the nearest alternative held for them."""
    slot.status = "cancelled"
    slot.cancel_reason = reason
    affected = (
        await session.scalars(
            select(Booking)
            .where(Booking.slot_id == slot.id, Booking.status.in_(ACTIVE))
            .with_for_update()
        )
    ).all()
    branch = await session.get(Branch, slot.branch_id)
    settings = await config.effective(session, slot.branch_id)
    for booking in affected:
        application = await session.get(Application, booking.application_id, with_for_update=True)
        applicant = await session.get(Applicant, application.applicant_id) if application else None
        if application is None or applicant is None:
            continue
        await cancel(
            session,
            booking=booking,
            application=application,
            reason="slot_cancelled",
            offer_seat=False,
        )
        alternative: dict[str, Any] | None = None
        branches = [slot.branch_id]
        if slot.kind == "group_interview":
            branches = await interview_branches(session, application, branches)
        alternatives = await free_slots(
            session,
            branch_ids=branches,
            young_worker=applicant.legal_age_band == "young_worker",
            kind=slot.kind,
            cutoff_hours=settings.booking_cutoff_hours,
            limit=1,
            exclude=[slot.id],
        )
        if alternatives and slot.kind == "group_interview":
            try:
                held, _ = await hold(
                    session,
                    application=application,
                    applicant=applicant,
                    slot_id=alternatives[0]["slot_id"],
                    settings=settings,
                    minutes=settings.scheduling.waitlist_hold_minutes,
                    via_waitlist=True,
                )
                alternative = alternatives[0]
                entry = await join_waitlist(
                    session, application=application, branch_id=slot.branch_id, kind=slot.kind
                )
                entry.status = "offered"
                entry.offered_booking_id = held.id
                entry.offer_expires_at = held.hold_expires_at
            except Problem:
                alternative = None
        portal = await tokens.issue(session, application, "portal")
        await messaging.queue(
            session,
            application=application,
            kind="slot_cancelled",
            variables={
                "when": slot_display(slot.starts_at),
                "branch": branch.name if branch else "",
                "reason": reason[:60],
                "portal_url": apply_url(f"/me/{portal}"),
            },
            key=f"{booking.id}:slot_cancelled",
            ref_id=booking.id,
        )
        if alternative is not None:
            log.info("alternative_held", booking_id=booking.id, slot_id=alternative["slot_id"])
    return len(affected)


async def recompute_capacity(session: AsyncSession, branch_id: str) -> int:
    """Nightly: effective capacity of future slots without bookings from the attendance rate."""
    settings = await config.effective(session, branch_id)
    factor = await attendance_factor(session, branch_id, settings.overbook_cap)
    templates = {
        t.id: t.overbook_cap
        for t in (
            await session.scalars(
                select(CapacityTemplate).where(CapacityTemplate.branch_id == branch_id)
            )
        ).all()
    }
    used = select(Booking.slot_id).distinct()
    slots = (
        await session.scalars(
            select(Slot).where(
                Slot.branch_id == branch_id,
                Slot.status == "open",
                Slot.starts_at > clock.now(),
                Slot.id.not_in(used),
            )
        )
    ).all()
    changed = 0
    for slot in slots:
        cap = templates.get(slot.template_id or "")
        value = effective_capacity(slot.capacity, min(factor, cap) if cap else factor)
        if value != slot.effective_capacity:
            slot.effective_capacity = value
            changed += 1
    return changed


def new_task(
    *,
    tenant_id: str,
    branch_id: str | None,
    kind: str,
    ref: str,
    title: str,
    due_in: timedelta,
    assignee_id: str | None = None,
    data: dict[str, Any] | None = None,
) -> Task:
    return Task(
        id=new_id("tsk"),
        tenant_id=tenant_id,
        branch_id=branch_id,
        kind=kind,
        ref=ref,
        title=title,
        assignee_id=assignee_id,
        due_at=clock.now() + due_in,
        data=data or {},
    )
