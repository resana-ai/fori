"""Slots, attendance, bookings, check-in, offline sync and the waitlist (branch app)."""

from datetime import datetime, time, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from fori_api import clock
from fori_api.access import Access, access
from fori_api.concurrency import check_if_match, set_etag
from fori_api.deps import PlatformDep, TenantDB
from fori_api.domain.display import TEHRAN, slot_display
from fori_api.domain.shifts import overlaps_night
from fori_api.domain.tokens import hash_token
from fori_api.errors import Problem, problem_responses
from fori_api.idempotency import IdempotentRoute
from fori_api.ids import new_id
from fori_api.models.candidates import Applicant, Application, ApplySession
from fori_api.models.decisions import Note
from fori_api.models.org import Branch
from fori_api.models.scheduling import Booking, Slot, WaitlistEntry
from fori_api.models.work import OfflineOp, Task
from fori_api.ratelimit import check
from fori_api.schemas.common import PlausibleDate
from fori_api.schemas.work import (
    AttendanceOut,
    AttendanceRow,
    BookingCancelIn,
    BookingMoveIn,
    BookingRow,
    CheckInIn,
    GenerateIn,
    GenerateOut,
    OfflineResult,
    OfflineSyncIn,
    OfflineSyncOut,
    SlotCheckInIn,
    SlotIn,
    SlotOut,
    SlotPatch,
    WaitlistRow,
)
from fori_api.services import billing, config, decisions, messaging, scheduling, tokens
from fori_api.services.common import cipher, get
from fori_api.services.events import audit
from fori_common.persian import to_latin_digits
from fori_common.phone import mask_phone

router = APIRouter(tags=["slots"], route_class=IdempotentRoute)

Lead = Annotated[Access, Depends(access("fori.slots:read", "shift_lead"))]
LeadWrite = Annotated[Access, Depends(access("fori.slots:write", "shift_lead"))]
Manager = Annotated[Access, Depends(access("fori.slots:write", "branch_manager"))]
ManagerRead = Annotated[Access, Depends(access("fori.slots:read", "branch_manager"))]
IfMatch = Annotated[str | None, Header(description="ETag of the copy you edited")]


def hosts(slot: Slot, who: Access) -> bool:
    """A shift lead sees only slots they host (or, without hosts, slots of their branches)."""
    if who.can("branch_manager", slot.branch_id):
        return True
    return slot.branch_id in who.lead_branches and (
        not slot.host_user_ids or who.user_id in slot.host_user_ids
    )


async def load_slot(
    session: AsyncSession, who: Access, slot_id: str, *, lock: bool = False
) -> Slot:
    slot = await get(session, Slot, slot_id, lock=lock)
    if not hosts(slot, who):
        raise Problem(403, "branch-scope-denied", "Outside your branches")
    return slot


async def slot_rows(session: AsyncSession, slots: list[Slot]) -> list[SlotOut]:
    counts = await scheduling.counts(session, [s.id for s in slots])
    names = {
        b.id: b.name
        for b in (
            await session.scalars(select(Branch).where(Branch.id.in_({s.branch_id for s in slots})))
        ).all()
    }
    return [
        SlotOut(
            id=s.id,
            branch_id=s.branch_id,
            branch_name=names.get(s.branch_id),
            kind=s.kind,
            starts_at=s.starts_at,
            display=slot_display(s.starts_at),
            duration_min=s.duration_min,
            capacity=s.capacity,
            effective_capacity=s.effective_capacity,
            booked=counts[s.id]["booked"],
            confirmed=counts[s.id]["confirmed"],
            attended=counts[s.id]["attended"],
            no_show=counts[s.id]["no_show"],
            call=counts[s.id]["call"],
            free=max(0, s.effective_capacity - counts[s.id]["booked"]) if s.status == "open" else 0,
            host_user_ids=list(s.host_user_ids),
            trial_pay={"amount": s.trial_pay, "currency": "IRR"}
            if s.trial_pay is not None
            else None,
            includes_night=s.includes_night,
            status=s.status,
            source=s.source,
            version=s.version,
        )
        for s in slots
    ]


@router.get("/slots", summary="Slots by branch and day range (today by default)")
async def list_slots(
    session: TenantDB,
    who: Lead,
    branch_id: str | None = None,
    from_date: Annotated[PlausibleDate | None, Query(alias="from")] = None,
    to_date: Annotated[PlausibleDate | None, Query(alias="to")] = None,
    kind: Annotated[str | None, Query(pattern="^(group_interview|trial_shift)$")] = None,
    only_free: bool = False,
) -> list[SlotOut]:
    today = clock.now().astimezone(TEHRAN).date()
    start = from_date or today
    end = to_date or start
    if (end - start).days > 28:
        raise Problem(422, "validation-error", "Invalid input", "at most 28 days")
    stmt = select(Slot).where(
        Slot.starts_at >= datetime.combine(start, time(0), TEHRAN),
        Slot.starts_at < datetime.combine(end + timedelta(days=1), time(0), TEHRAN),
    )
    if branch_id:
        stmt = stmt.where(Slot.branch_id == branch_id)
    scope = who.branches("shift_lead")
    if scope is not None:
        stmt = stmt.where(Slot.branch_id.in_(scope))
    if kind:
        stmt = stmt.where(Slot.kind == kind)
    slots = [
        s for s in (await session.scalars(stmt.order_by(Slot.starts_at))).all() if hosts(s, who)
    ]
    rows = await slot_rows(session, slots)
    return [r for r in rows if r.free > 0] if only_free else rows


@router.post(
    "/slots",
    status_code=201,
    summary="A one-off slot for a specific day",
    responses=problem_responses(402),
)
async def create_slot(
    body: SlotIn, session: TenantDB, who: Manager, platform: PlatformDep, response: Response
) -> SlotOut:
    who.require("branch_manager", body.branch_id)
    branch = await get(session, Branch, body.branch_id)
    if branch.status != "active":
        raise Problem(409, "conflict", "Archived branch")
    local = body.starts_at.astimezone(TEHRAN)
    same_day = await session.scalars(
        select(Slot.id).where(
            Slot.branch_id == branch.id,
            Slot.starts_at >= datetime.combine(local.date(), time(0), TEHRAN),
            Slot.starts_at < datetime.combine(local.date() + timedelta(days=1), time(0), TEHRAN),
        )
    )
    if len(same_day.all()) >= 20:
        raise Problem(422, "validation-error", "At most 20 slots per day per branch")
    await billing.ensure_active_branch(session, platform, who.tenant_id, branch.id)
    end = (local + timedelta(minutes=body.duration_min)).time()
    slot = Slot(
        id=new_id("slt"),
        tenant_id=who.tenant_id,
        branch_id=branch.id,
        kind=body.kind,
        starts_at=body.starts_at,
        duration_min=body.duration_min,
        capacity=body.capacity,
        effective_capacity=body.capacity,
        host_user_ids=body.host_user_ids,
        trial_pay=body.trial_pay,
        source="manual",
        includes_night=overlaps_night(local.time(), end),
    )
    session.add(slot)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise Problem(409, "conflict", "A slot already starts at that time") from exc
    set_etag(response, slot.version)
    return (await slot_rows(session, [slot]))[0]


@router.post(
    "/slots/generate",
    summary="Create slots from capacity templates for a period (dry_run previews)",
    responses=problem_responses(402),
)
async def generate_slots(
    body: GenerateIn, session: TenantDB, who: Manager, platform: PlatformDep
) -> GenerateOut:
    who.require_all("branch_manager", body.branch_ids)
    planned = await scheduling.generate(
        session,
        platform,
        tenant_id=who.tenant_id,
        branch_ids=body.branch_ids,
        today=body.from_date,
        horizon_days=body.horizon_days,
        dry_run=body.dry_run,
        strict=True,
    )
    return GenerateOut(
        dry_run=body.dry_run,
        count=len(planned),
        slots=[
            {
                "branch_id": p.branch_id,
                "kind": p.kind,
                "starts_at": p.starts_at,
                "display": slot_display(p.starts_at),
                "capacity": p.capacity,
                "effective_capacity": p.effective_capacity,
                "includes_night": p.includes_night,
            }
            for p in planned
        ],
    )


@router.get("/slots/{slot_id}", summary="One slot with its counts")
async def get_slot(slot_id: str, session: TenantDB, who: Lead, response: Response) -> SlotOut:
    slot = await load_slot(session, who, slot_id)
    set_etag(response, slot.version)
    return (await slot_rows(session, [slot]))[0]


@router.patch(
    "/slots/{slot_id}",
    summary="Change capacity or hosts, or cancel with a reason (bookers are told)",
    responses=problem_responses(412, 428),
)
async def update_slot(
    slot_id: str,
    body: SlotPatch,
    session: TenantDB,
    who: Manager,
    platform: PlatformDep,
    response: Response,
    if_match: IfMatch = None,
) -> SlotOut:
    slot = await load_slot(session, who, slot_id, lock=True)
    who.require("branch_manager", slot.branch_id)
    check_if_match(if_match, slot.version)
    if body.status == "cancelled":
        affected = await scheduling.cancel_slot(
            session, platform, slot=slot, reason=body.reason or ""
        )
        audit(
            session,
            who.principal,
            tenant_id=who.tenant_id,
            action="slot.cancelled",
            target=slot.id,
            details={"bookings": affected},
        )
    if body.capacity is not None and body.capacity != slot.capacity:
        counts = (await scheduling.counts(session, [slot.id]))[slot.id]
        firm = counts["booked"]
        if body.capacity < firm:
            raise Problem(
                422,
                "capacity-below-booked",
                "Capacity below confirmed bookings",
                booked=firm,
            )
        factor = slot.effective_capacity / slot.capacity if slot.capacity else 1.0
        slot.capacity = body.capacity
        slot.effective_capacity = max(body.capacity, int(body.capacity * factor))
        if slot.effective_capacity > firm:
            session.info.setdefault("freed_slots", []).append(slot.id)
    if body.host_user_ids is not None:
        slot.host_user_ids = body.host_user_ids
    slot.version += 1
    await scheduling.after_commit_offers(session, platform)
    set_etag(response, slot.version)
    return (await slot_rows(session, [slot]))[0]


async def _attendance(
    session: AsyncSession, slot: Slot, *, show_tasks: bool = False
) -> list[AttendanceRow]:
    rows = (
        await session.execute(
            select(Booking, Application, Applicant)
            .join(Application, Application.id == Booking.application_id)
            .join(Applicant, Applicant.id == Application.applicant_id)
            .where(
                Booking.slot_id == slot.id,
                Booking.status.in_(("held", "booked", "confirmed", "attended", "no_show")),
            )
            .order_by(Applicant.name)
        )
    ).all()
    follow_ups: dict[str, str] = {}
    if show_tasks and any(b.call_flag for b, _, _ in rows):
        tasks = await session.scalars(
            select(Task).where(
                Task.branch_id == slot.branch_id,
                Task.kind == "call_applicant",
                Task.status.in_(("open", "snoozed")),
                Task.ref.in_([a.id for b, a, _ in rows if b.call_flag]),
            )
        )
        follow_ups = {
            task.data["booking_id"]: task.id for task in tasks if task.data.get("booking_id")
        }
    out = [
        AttendanceRow(
            booking_id=b.id,
            application_id=a.id,
            first_name=p.name.split(" ")[0] if p.name else "",
            phone_masked=mask_phone(cipher().decrypt(p.tenant_id, p.phone_enc))
            if p.phone_enc
            else "",
            status=b.status,
            confirmation=b.confirmation_answer,
            call_flag=b.call_flag,
            call_task_id=follow_ups.get(b.id) if b.call_flag else None,
            late=b.late,
            checked_in_at=b.checked_in_at,
            walk_in=b.checkin_method == "walk_in",
        )
        for b, a, p in rows
    ]
    pending = (
        await session.scalars(
            select(ApplySession).where(
                ApplySession.step == "walk_in", ApplySession.submitted_at.is_(None)
            )
        )
    ).all()
    out += [
        AttendanceRow(
            booking_id=None,
            application_id=None,
            first_name=f"حضوری {i + 1}",
            phone_masked="",
            status="pending_consent",
            confirmation=None,
            call_flag=False,
            late=False,
            checked_in_at=None,
            walk_in=True,
            pending_consent=True,
        )
        for i, s in enumerate(pending)
        if (s.answers_partial.get("walk_in") or {}).get("slot_id") == slot.id
    ]
    return out


@router.get("/slots/{slot_id}/attendance", summary="Attendance list with confirmation states")
async def attendance(slot_id: str, session: TenantDB, who: Lead) -> AttendanceOut:
    slot = await load_slot(session, who, slot_id)
    return AttendanceOut(
        slot=(await slot_rows(session, [slot]))[0],
        rows=await _attendance(session, slot, show_tasks=who.can("branch_manager", slot.branch_id)),
    )


@router.get(
    "/slots/{slot_id}/attendance/print",
    summary="Printable attendance list (PDF through Core documents)",
)
async def attendance_print(
    slot_id: str, session: TenantDB, who: Lead, platform: PlatformDep
) -> dict[str, Any]:
    slot = await load_slot(session, who, slot_id)
    rows = await _attendance(session, slot)
    branch = await get(session, Branch, slot.branch_id)
    file_id = await platform.render_document(
        org_id=who.tenant_id,
        template="fori.attendance_list",
        data={
            "branch": branch.name,
            "slot": slot_display(slot.starts_at, with_year=True),
            "rows": [
                {
                    "name": r.first_name,
                    "phone": r.phone_masked,
                    "confirmation": r.confirmation or "",
                }
                for r in rows
            ],
        },
        fmt="pdf",
    )
    url = await platform.file_url(file_id, ttl_seconds=300, org_id=who.tenant_id)
    return {"file_id": file_id, "url": url}


@router.post(
    "/slots/{slot_id}/check-in",
    summary="Check in by the 4-digit code or the QR from the applicant's phone",
)
async def slot_check_in(
    slot_id: str, body: SlotCheckInIn, session: TenantDB, who: LeadWrite
) -> dict[str, Any]:
    slot = await load_slot(session, who, slot_id)
    booking: Booking | None = None
    if body.qr_token:
        booking_id = scheduling.verify_qr(body.qr_token, clock.now().astimezone(TEHRAN).date())
        booking = await session.get(Booking, booking_id or "", with_for_update=True)
        method = "qr"
    elif body.code:
        code = to_latin_digits(body.code)
        for candidate in (
            await session.scalars(
                select(Booking)
                .where(
                    Booking.slot_id == slot.id,
                    Booking.status.in_(("booked", "confirmed", "attended")),
                )
                .with_for_update()
            )
        ).all():
            if candidate.checkin_code_hash == hash_token(f"{candidate.id}:{code}"):
                booking = candidate
                break
        method = "code"
    else:
        raise Problem(422, "validation-error", "Invalid input", "code or qr_token")
    if booking is None or booking.slot_id != slot.id:
        raise Problem(404, "not-found", "No booking with this code in this slot")
    settings = await config.effective(session, slot.branch_id)
    applied = await scheduling.check_in(session, booking=booking, method=method, settings=settings)
    return {
        "booking_id": booking.id,
        "status": booking.status,
        "late": booking.late,
        "duplicate": not applied,
    }


# --- bookings -----------------------------------------------------------------------------------


async def load_booking(
    session: AsyncSession, who: Access, booking_id: str, *, lock: bool = True
) -> tuple[Booking, Slot]:
    booking = await get(session, Booking, booking_id, lock=lock)
    slot = await load_slot(session, who, booking.slot_id)
    return booking, slot


@router.get("/bookings", summary="Bookings by branch, day and status")
async def list_bookings(
    session: TenantDB,
    who: Lead,
    branch_id: str | None = None,
    day: PlausibleDate | None = None,
    status: Annotated[
        str | None, Query(pattern="^(held|booked|confirmed|cancelled|attended|no_show)$")
    ] = None,
) -> list[BookingRow]:
    target = day or clock.now().astimezone(TEHRAN).date()
    stmt = (
        select(Booking, Slot, Applicant)
        .join(Slot, Slot.id == Booking.slot_id)
        .join(Application, Application.id == Booking.application_id)
        .join(Applicant, Applicant.id == Application.applicant_id)
        .where(
            Slot.starts_at >= datetime.combine(target, time(0), TEHRAN),
            Slot.starts_at < datetime.combine(target + timedelta(days=1), time(0), TEHRAN),
        )
    )
    scope = who.branches("shift_lead")
    if scope is not None:
        stmt = stmt.where(Slot.branch_id.in_(scope))
    if branch_id:
        stmt = stmt.where(Slot.branch_id == branch_id)
    if status:
        stmt = stmt.where(Booking.status == status)
    rows = (await session.execute(stmt.order_by(Slot.starts_at))).all()
    return [
        BookingRow(
            id=b.id,
            application_id=b.application_id,
            slot_id=s.id,
            branch_id=s.branch_id,
            starts_at=s.starts_at,
            display=slot_display(s.starts_at),
            status=b.status,
            confirmation=b.confirmation_answer,
            call_flag=b.call_flag,
            late=b.late,
            checked_in_at=b.checked_in_at,
            first_name=p.name.split(" ")[0] if p.name else "",
        )
        for b, s, p in rows
        if hosts(s, who)
    ]


@router.post("/bookings/{booking_id}/check-in", summary="Check in (code, QR or by name)")
async def check_in(
    booking_id: str, body: CheckInIn, session: TenantDB, who: LeadWrite
) -> dict[str, Any]:
    booking, slot = await load_booking(session, who, booking_id)
    code = to_latin_digits(body.code or "")
    if body.method == "code" and booking.checkin_code_hash != hash_token(f"{booking.id}:{code}"):
        raise Problem(422, "validation-error", "Wrong check-in code")
    if body.method == "qr" and (
        not body.qr_token
        or scheduling.verify_qr(body.qr_token, clock.now().astimezone(TEHRAN).date()) != booking.id
    ):
        raise Problem(422, "validation-error", "Invalid QR")
    settings = await config.effective(session, slot.branch_id)
    applied = await scheduling.check_in(
        session, booking=booking, method=body.method, settings=settings, at=body.at
    )
    return {
        "booking_id": booking.id,
        "status": booking.status,
        "late": booking.late,
        "duplicate": not applied,
    }


@router.post("/bookings/{booking_id}/undo-check-in", summary="A mistaken check-in, within 2 hours")
async def undo_check_in(booking_id: str, session: TenantDB, who: LeadWrite) -> dict[str, Any]:
    booking, _ = await load_booking(session, who, booking_id)
    await scheduling.undo_check_in(session, booking=booking)
    return {"booking_id": booking.id, "status": booking.status}


@router.post("/bookings/{booking_id}/no-show", summary="Record a no-show (one rebooking offered)")
async def no_show(booking_id: str, session: TenantDB, who: LeadWrite) -> dict[str, Any]:
    booking, slot = await load_booking(session, who, booking_id)
    if slot.starts_at > clock.now():
        raise Problem(409, "invalid-transition", "The slot has not started yet")
    application = await get(session, Application, booking.application_id, lock=True)
    await scheduling.mark_no_show(session, booking=booking, application=application)
    return {"booking_id": booking.id, "status": booking.status}


@router.post(
    "/bookings/{booking_id}/move",
    summary="Propose another slot; it happens only if the applicant accepts",
)
async def move_booking(
    booking_id: str, body: BookingMoveIn, session: TenantDB, who: Manager
) -> dict[str, Any]:
    booking, slot = await load_booking(session, who, booking_id)
    who.require("branch_manager", slot.branch_id)
    target = await get(session, Slot, body.slot_id)
    if target.branch_id != slot.branch_id or target.status != "open" or target.kind != slot.kind:
        raise Problem(422, "validation-error", "Choose an open slot of the same branch and kind")
    if booking.status not in ("booked", "confirmed"):
        raise Problem(409, "invalid-transition", "Not allowed in the current status")
    booking.proposed_slot_id = target.id
    application = await get(session, Application, booking.application_id)
    token = await tokens.issue(session, application, "move", ref_id=booking.id)
    branch = await get(session, Branch, slot.branch_id)
    await messaging.queue(
        session,
        application=application,
        kind="move_offer",
        variables={
            "branch": branch.name,
            "when": slot_display(target.starts_at),
            "portal_url": scheduling.apply_url(f"/c/{token}"),
        },
        key=f"{booking.id}:move:{target.id}",
        ref_id=booking.id,
    )
    return {"booking_id": booking.id, "proposed_slot_id": target.id, "status": "proposed"}


@router.post("/bookings/{booking_id}/cancel", summary="Branch cancels a booking with a reason")
async def cancel_booking(
    booking_id: str, body: BookingCancelIn, session: TenantDB, who: Manager, platform: PlatformDep
) -> dict[str, Any]:
    booking, slot = await load_booking(session, who, booking_id)
    who.require("branch_manager", slot.branch_id)
    application = await get(session, Application, booking.application_id, lock=True)
    await scheduling.cancel(session, booking=booking, application=application, reason="branch")
    portal_token = await tokens.issue(session, application, "portal")
    branch = await get(session, Branch, slot.branch_id)
    await messaging.queue(
        session,
        application=application,
        kind="slot_cancelled",
        variables={
            "when": slot_display(slot.starts_at),
            "branch": branch.name,
            "reason": body.reason[:60],
            "portal_url": scheduling.apply_url(f"/me/{portal_token}"),
        },
        key=f"{booking.id}:branch_cancel",
        ref_id=booking.id,
    )
    await scheduling.after_commit_offers(session, platform)
    audit(
        session,
        who.principal,
        tenant_id=who.tenant_id,
        action="booking.cancelled",
        target=booking.id,
    )
    return {"booking_id": booking.id, "status": booking.status}


# --- offline sync -------------------------------------------------------------------------------


@router.post(
    "/offline-sync",
    summary="Queued check-ins, decisions and notes from a phone that was offline",
)
async def offline_sync(
    body: OfflineSyncIn,
    request: Request,
    response: Response,
    session: TenantDB,
    who: LeadWrite,
    platform: PlatformDep,
) -> OfflineSyncOut:
    await check(request, response, "offline_sync", f"{who.user_id}:{body.device_id}")
    results: list[OfflineResult] = []
    for item in sorted(body.items, key=lambda i: i.client_at):
        # the key is claimed before the action runs: a queue sent again, even while the first sync
        # is still saving, gets its items back as duplicates instead of applied twice
        claimed = await session.scalar(
            insert(OfflineOp)
            .values(
                id=new_id("oop"),
                tenant_id=who.tenant_id,
                idempotency_key=item.idempotency_key,
                device_id=body.device_id,
                user_id=who.user_id,
                op=item.op,
                client_at=item.client_at,
                result="applied",
            )
            .on_conflict_do_nothing(constraint="uq_offline_ops_key")
            .returning(OfflineOp.id)
        )
        if claimed is None:
            results.append(OfflineResult(idempotency_key=item.idempotency_key, result="duplicate"))
            continue
        result, detail = await _apply_offline(session, platform, who, item)
        await session.execute(
            update(OfflineOp).where(OfflineOp.id == claimed).values(result=result, detail=detail)
        )
        results.append(
            OfflineResult(idempotency_key=item.idempotency_key, result=result, detail=detail)
        )
    return OfflineSyncOut(results=results)


async def _apply_offline(
    session: AsyncSession, platform: Any, who: Access, item: Any
) -> tuple[str, dict[str, Any]]:
    """Apply one queued action; a newer server state wins and the item becomes a conflict."""
    try:
        outcome = await _run_offline(session, platform, who, item)
    except decisions.Conflict as exc:
        return "conflict", {"reason": str(exc)}
    except Problem as exc:
        return "conflict", {"reason": exc.slug}
    return outcome


async def _run_offline(
    session: AsyncSession, platform: Any, who: Access, item: Any
) -> tuple[str, dict[str, Any]]:
    if item.op == "check_in":
        booking, slot = await load_booking(session, who, item.booking_id or "")
        if booking.status == "cancelled":
            return "conflict", {"reason": "booking cancelled on the server"}
        settings = await config.effective(session, slot.branch_id)
        applied = await scheduling.check_in(
            session,
            booking=booking,
            method=item.method or "manual",
            settings=settings,
            at=item.client_at,
        )
        return ("applied" if applied else "duplicate"), {"booking_id": booking.id}
    if item.op == "decision":
        if item.decision is None:
            return "conflict", {"reason": "missing decision"}
        application = await get(session, Application, item.application_id or "", lock=True)
        decision = await decisions.decide(
            session,
            platform,
            who,
            application=application,
            type=item.decision.type,
            reason_code=item.decision.reason_code,
            note=item.decision.note,
            offline_at=item.client_at,
        )
        return "applied", {"decision_id": decision.id}
    application = await get(session, Application, item.application_id or "")
    note = Note(
        id=new_id("nte"),
        tenant_id=who.tenant_id,
        application_id=application.id,
        author_id=who.user_id,
        body=item.note or "",
    )
    session.add(note)
    return "applied", {"note_id": note.id}


# --- waitlist -----------------------------------------------------------------------------------


@router.get("/waitlist", summary="A branch's waitlist in FIFO order (read-only)")
async def waitlist(
    session: TenantDB,
    who: ManagerRead,
    branch_id: str,
    kind: Annotated[str, Query(pattern="^(group_interview|trial_shift)$")] = "group_interview",
) -> list[WaitlistRow]:
    who.require("branch_manager", branch_id)
    rows = (
        await session.execute(
            select(WaitlistEntry, Applicant)
            .join(Application, Application.id == WaitlistEntry.application_id)
            .join(Applicant, Applicant.id == Application.applicant_id)
            .where(
                WaitlistEntry.branch_id == branch_id,
                WaitlistEntry.kind == kind,
                WaitlistEntry.status.in_(("waiting", "offered")),
            )
            .order_by(WaitlistEntry.position)
        )
    ).all()
    return [
        WaitlistRow(
            id=e.id,
            branch_id=e.branch_id,
            kind=e.kind,
            application_id=e.application_id,
            first_name=p.name.split(" ")[0] if p.name else "",
            position=i + 1,
            status=e.status,
            offer_expires_at=e.offer_expires_at,
            unanswered_offers=e.unanswered_offers,
        )
        for i, (e, p) in enumerate(rows)
    ]


@router.delete(
    "/waitlist/{entry_id}",
    status_code=204,
    summary="Remove from the waitlist only at the applicant's own request (reason recorded)",
)
async def remove_waitlist(
    entry_id: str,
    session: TenantDB,
    who: Manager,
    reason: Annotated[str, Query(min_length=3, max_length=200)],
) -> Response:
    entry = await get(session, WaitlistEntry, entry_id, lock=True)
    who.require("branch_manager", entry.branch_id)
    entry.status = "removed"
    entry.left_reason = f"applicant: {reason}"[:40]
    audit(
        session, who.principal, tenant_id=who.tenant_id, action="waitlist.removed", target=entry.id
    )
    return Response(status_code=204)
