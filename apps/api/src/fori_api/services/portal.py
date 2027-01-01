"""The applicant portal and every action an applicant takes with a candidate token (spec §3
"portal, privacy and support"): bookings, the 24-hour check, reschedule, cancel, the waitlist,
branch-proposed moves and transfers, pool, voluntary self-identification, human review, withdrawal,
"my data", device verification, "talk to a person" and abuse reports.
"""

from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from fori_api import clock
from fori_api.domain import statuses
from fori_api.domain.calendar import holiday_dates
from fori_api.domain.display import TEHRAN, slot_display
from fori_api.domain.rules import (
    DOCUMENT_TYPES,
    Rule,
    english_verdict,
    normalize_rules,
    rules_from_json,
)
from fori_api.errors import Problem
from fori_api.ids import new_id
from fori_api.models.candidates import Applicant, Application, SelfId
from fori_api.models.decisions import DocumentRequest, Offer, ReviewRequest
from fori_api.models.hiring import AbuseReport, Requisition, RuleSet
from fori_api.models.org import Branch
from fori_api.models.scheduling import Booking, Slot, WaitlistEntry
from fori_api.models.work import InboxMessage, InboxThread, Task
from fori_api.platform import Platform
from fori_api.services import (
    apply,
    config,
    messaging,
    posters,
    requisitions,
    scheduling,
    screening,
    tokens,
)
from fori_api.services.common import bind_tenant, cipher, global_phone_key
from fori_api.services.lifecycle import set_status
from fori_api.services.tokens import Resolved

STATUS_FA = {
    "submitted": "ثبت شد",
    "eligible": "شرایط را دارید؛ وقت مصاحبه بگیرید",
    "not_eligible": "شرایط این آگهی را ندارید",
    "needs_review": "منتظر بررسی",
    "waitlisted": "در فهرست انتظار",
    "booked": "وقت مصاحبه دارید",
    "interviewed": "مصاحبه انجام شد",
    "trial": "روز آزمایشی",
    "on_hold": "در حال تصمیم‌گیری",
    "offered": "پیشنهاد کار برایتان فرستاده شد",
    "hired": "استخدام شدید",
    "rejected": "این بار نشد",
    "withdrawn": "انصراف دادید",
}


def add_business_days(start: datetime, days: int) -> datetime:
    """Working days in Iran: Saturday to Thursday, minus official holidays."""
    local = start.astimezone(TEHRAN)
    off = holiday_dates(local.date(), local.date() + timedelta(days=days * 3 + 14))
    current = local
    added = 0
    while added < days:
        current += timedelta(days=1)
        if current.weekday() != 4 and current.date() not in off:  # Friday = 4
            added += 1
    return current


async def portal(
    session: AsyncSession, resolved: Resolved, *, language: str = "fa"
) -> dict[str, Any]:
    """Everything the person has in this organisation; no staff notes, no other people."""
    applicant = resolved.applicant
    applications = (
        await session.scalars(
            select(Application)
            .where(Application.applicant_id == applicant.id)
            .order_by(Application.applied_at.desc())
        )
    ).all()
    items = [await application_card(session, a, applicant) for a in applications]
    if language == "en":
        # Load the evaluated rule revisions together, even after the ad has been edited.
        versions = {
            (a.requisition_id, a.rule_set_version)
            for a in applications
            if a.rule_set_version and any(v["result"] != "eligible" for v in a.verdicts)
        }
        snapshots: dict[tuple[str, int], list[Rule]] = {}
        if versions:
            key = tuple_(RuleSet.requisition_id, RuleSet.version)
            rows = await session.scalars(select(RuleSet).where(key.in_(list(versions))))
            snapshots = {(r.requisition_id, r.version): rules_from_json(r.rules) for r in rows}
        default = normalize_rules([])
        for application, card in zip(applications, items, strict=True):
            revision = application.rule_set_version
            key_pair = (application.requisition_id, revision)
            rules = snapshots.get(key_pair, []) if revision else default
            card["verdicts"] = [
                english_verdict(v, rules, application.answers) for v in card["verdicts"]
            ]
    return {
        "first_name": applicant.name.split(" ")[0] if applicant.name else "",
        "phone_masked": _mask(applicant),
        "pool": {"opt_in": applicant.pool_opt_in, "until": applicant.pool_until},
        "applications": items,
        "current_application_id": resolved.application.id,
        "notice_version": apply.NOTICE_VERSION,
    }


def _mask(applicant: Applicant) -> str:
    from fori_common.phone import mask_phone

    return mask_phone(cipher().decrypt(applicant.tenant_id, applicant.phone_enc))


async def application_card(
    session: AsyncSession, application: Application, applicant: Applicant
) -> dict[str, Any]:
    requisition = await session.get(Requisition, application.requisition_id)
    names = {
        b.id: b.name
        for b in (
            await session.scalars(select(Branch).where(Branch.id.in_(application.branch_prefs)))
        ).all()
    }
    booking = await scheduling.active_booking(session, application.id)
    last = booking or await session.scalar(
        select(Booking)
        .where(Booking.application_id == application.id)
        .order_by(Booking.created_at.desc())
    )
    booking_view = None
    if last is not None:
        booking_view = await scheduling.booking_view(session, last, application)
        slot = await session.get(Slot, last.slot_id)
        if slot and last.status in ("booked", "confirmed"):
            qr = scheduling.qr_token(last.id, slot.starts_at.astimezone(TEHRAN).date())
            booking_view["qr_token"] = qr
            booking_view["qr_svg"] = posters.checkin_svg(qr)
        if last.proposed_slot_id:
            proposed = await session.get(Slot, last.proposed_slot_id)
            booking_view["proposed"] = scheduling.slot_view(proposed) if proposed else None
    waitlist = (
        await session.scalars(
            select(WaitlistEntry).where(
                WaitlistEntry.application_id == application.id,
                WaitlistEntry.status.in_(("waiting", "offered")),
            )
        )
    ).all()
    documents = (
        await session.scalars(
            select(DocumentRequest).where(
                DocumentRequest.application_id == application.id,
                DocumentRequest.status == "open",
            )
        )
    ).all()
    offer = await session.scalar(
        select(Offer).where(
            Offer.application_id == application.id, Offer.status.in_(("sent", "accepted"))
        )
    )
    review = await session.scalar(
        select(ReviewRequest)
        .where(ReviewRequest.application_id == application.id)
        .order_by(ReviewRequest.created_at.desc())
    )
    fixable = not application.answers_fixed and application.status in (
        "not_eligible",
        "needs_review",
    )
    eligible = scheduling.eligible_branch_ids(application)
    bookable = set(await scheduling.interview_branches(session, application, eligible))
    return {
        "application_id": application.id,
        "title": requisition.title if requisition else "",
        "status": application.status,
        "status_label": STATUS_FA.get(application.status, application.status),
        "applied_at": application.applied_at,
        "verdicts": [
            {
                **v,
                "branch_name": names.get(v["branch_id"], ""),
                "booking_open": v["branch_id"] in bookable,
            }
            for v in application.verdicts
        ],
        "booking": booking_view,
        "rebook_allowed": application.rebook_allowed,
        "waitlist": [
            {
                "entry_id": w.id,
                "branch_id": w.branch_id,
                "branch_name": names.get(w.branch_id, ""),
                "status": w.status,
                "offer_expires_at": w.offer_expires_at,
            }
            for w in waitlist
        ],
        "documents": [
            {
                "request_id": d.id,
                "due_at": d.due_at,
                "items": [
                    {
                        "doc_type": i["doc_type"],
                        "label": DOCUMENT_TYPES.get(i["doc_type"], ""),
                        "status": i["status"],
                    }
                    for i in d.items
                ],
            }
            for d in documents
        ],
        "offer": {"offer_id": offer.id, "status": offer.status, "expires_at": offer.expires_at}
        if offer
        else None,
        "review": {"status": review.status, "answer": review.answer, "due_at": review.due_at}
        if review
        else None,
        "transfer_offer": application.transfer_offer,
        "fix": await _answers_view(session, application) if fixable else None,
        "actions": {
            "fix_answers": fixable,
            "human_review": application.status in ("not_eligible", "needs_review", "rejected")
            and (review is None or review.status != "open"),
            "book": bool(bookable)
            and (
                application.status in ("eligible", "waitlisted")
                or (
                    application.status == "booked"
                    and application.rebook_allowed
                    and booking is None
                )
            ),
            "withdraw": application.status not in statuses.FINAL_APPLICATION,
        },
    }


async def _answers_view(session: AsyncSession, application: Application) -> dict[str, Any] | None:
    """What "fix my answer" starts from: an open ad of the same requisition (for its questions,
    the applicant's first branch when it is open) and the answers as they stand."""
    openings = [
        o
        for o in await requisitions.openings_of(session, application.requisition_id)
        if o.status == "open" and not o.suspended
    ]
    if not openings:
        return None
    first = next((o for o in openings if o.branch_id in application.branch_prefs), openings[0])
    return {
        "slug": first.slug,
        "branch_prefs": application.branch_prefs,
        "shift_availability": application.shift_availability,
        "answers": application.answers,
    }


# --- bookings -----------------------------------------------------------------------------------


async def booking_for(session: AsyncSession, resolved: Resolved, *, lock: bool = True) -> Booking:
    """The booking a confirm/move token names, or the application's active booking.

    A link keeps working after a reschedule: it then names the booking that replaced its own."""
    booking = None
    if resolved.token.purpose in ("confirm", "move") and resolved.ref_id:
        booking = await session.get(Booking, resolved.ref_id, with_for_update=lock)
        if booking is not None and booking.cancel_reason == "rescheduled":
            booking = None
    if booking is None:
        booking = await scheduling.active_booking(session, resolved.application.id)
        if booking is not None and lock:
            booking = await session.get(
                Booking, booking.id, with_for_update=True, populate_existing=True
            )
    if booking is None:
        raise Problem(404, "not-found", "No booking")
    return booking


async def ensure_bookable_opening(
    session: AsyncSession, application: Application, slot_id: str
) -> Slot:
    slot = await session.get(Slot, slot_id)
    if slot is None:
        raise Problem(404, "not-found", "Not found")
    if slot.kind == "group_interview" and not await scheduling.interview_branches(
        session, application, [slot.branch_id]
    ):
        raise Problem(410, "opening-closed", "This opening is closed")
    return slot


async def book(
    session: AsyncSession,
    platform: Platform,
    resolved: Resolved,
    *,
    slot_id: str | None,
    hold_token: str | None,
) -> dict[str, Any]:
    application, applicant = resolved.application, resolved.applicant
    if application.status in statuses.FINAL_APPLICATION:
        raise Problem(409, "invalid-transition", "Not allowed in the current status")
    if hold_token:
        booking = await scheduling.find_hold(session, application, hold_token)
        slot = await session.get(Slot, booking.slot_id)
        settings = await config.effective(session, slot.branch_id if slot else None)
        return await scheduling.confirm(
            session,
            platform,
            application=application,
            applicant=applicant,
            booking=booking,
            settings=settings,
        )
    if not slot_id:
        raise Problem(422, "validation-error", "Invalid input", "slot_id or hold_token is required")
    slot = await ensure_bookable_opening(session, application, slot_id)
    if application.status == "booked" and not application.rebook_allowed:
        current = await scheduling.active_booking(session, application.id)
        if current is not None and current.status != "held":
            raise Problem(
                409,
                "active-booking-exists",
                "An active booking already exists",
                booking_id=current.id,
            )
    settings = await config.effective(session, slot.branch_id)
    booking, token = await scheduling.hold(
        session,
        application=application,
        applicant=applicant,
        slot_id=slot_id,
        settings=settings,
        for_trial=slot.kind == "trial_shift" and application.status == "trial",
    )
    branch = await session.get(Branch, slot.branch_id)
    return hold_view(booking, token, slot, branch)


def hold_view(booking: Booking, token: str, slot: Slot, branch: Branch | None) -> dict[str, Any]:
    return {
        "status": "held",
        "hold_token": token,
        "hold_expires_at": booking.hold_expires_at,
        "slot": scheduling.slot_view(slot, branch_name=branch.name if branch else None),
    }


async def answer_confirmation(
    session: AsyncSession, platform: Platform, resolved: Resolved, answer: str
) -> dict[str, Any]:
    booking = await booking_for(session, resolved)
    if booking.status not in ("booked", "confirmed"):
        raise Problem(409, "invalid-transition", "Not allowed in the current status")
    if answer == "reschedule":
        slot = await session.get(Slot, booking.slot_id)
        view = await scheduling.booking_view(session, booking, resolved.application)
        if view["reschedules_left"] == 0:
            view["alternatives"] = []
            return view
        branches = scheduling.eligible_branch_ids(resolved.application)
        if not slot or slot.kind == "group_interview":
            branches = await scheduling.interview_branches(session, resolved.application, branches)
        view["alternatives"] = await scheduling.free_slots(
            session,
            branch_ids=branches,
            young_worker=resolved.applicant.legal_age_band == "young_worker",
            kind=slot.kind if slot else "group_interview",
            exclude=[booking.slot_id],
        )
        return view
    await scheduling.answer_confirmation(
        session, booking=booking, application=resolved.application, answer=answer
    )
    await scheduling.after_commit_offers(session, platform)
    await scheduling.flush_staff_notes(session, platform, resolved.tenant_id)
    return await scheduling.booking_view(session, booking, resolved.application)


async def reschedule(
    session: AsyncSession, platform: Platform, resolved: Resolved, slot_id: str
) -> dict[str, Any]:
    booking = await booking_for(session, resolved)
    slot = await session.get(Slot, slot_id)
    settings = await config.effective(session, slot.branch_id if slot else None)
    await ensure_bookable_opening(session, resolved.application, slot_id)
    view = await scheduling.reschedule(
        session,
        platform,
        booking=booking,
        application=resolved.application,
        applicant=resolved.applicant,
        slot_id=slot_id,
        settings=settings,
    )
    await scheduling.after_commit_offers(session, platform)
    await scheduling.flush_staff_notes(session, platform, resolved.tenant_id)
    return view


async def cancel(session: AsyncSession, platform: Platform, resolved: Resolved) -> dict[str, Any]:
    booking = await booking_for(session, resolved)
    await scheduling.cancel(
        session, booking=booking, application=resolved.application, reason="candidate"
    )
    await scheduling.after_commit_offers(session, platform)
    await scheduling.flush_staff_notes(session, platform, resolved.tenant_id)
    return await scheduling.booking_view(session, booking, resolved.application)


async def answer_move(
    session: AsyncSession, platform: Platform, resolved: Resolved, accept: bool
) -> dict[str, Any]:
    booking = await booking_for(session, resolved)
    if not booking.proposed_slot_id:
        raise Problem(409, "invalid-transition", "No move was proposed")
    proposed = booking.proposed_slot_id
    booking.proposed_slot_id = None
    if not accept:
        return await scheduling.booking_view(session, booking, resolved.application)
    slot = await session.get(Slot, proposed)
    settings = await config.effective(session, slot.branch_id if slot else None)
    view = await scheduling.reschedule(
        session,
        platform,
        booking=booking,
        application=resolved.application,
        applicant=resolved.applicant,
        slot_id=proposed,
        settings=settings,
        by_branch=True,
    )
    await scheduling.after_commit_offers(session, platform)
    return view


async def checkin_qr(session: AsyncSession, resolved: Resolved) -> dict[str, Any]:
    booking = await booking_for(session, resolved, lock=False)
    slot = await session.get(Slot, booking.slot_id)
    if slot is None or booking.status not in ("booked", "confirmed"):
        raise Problem(409, "invalid-transition", "No active booking")
    qr = scheduling.qr_token(booking.id, slot.starts_at.astimezone(TEHRAN).date())
    return {
        "booking_id": booking.id,
        "qr_token": qr,
        "qr_svg": posters.checkin_svg(qr),
        "display": slot_display(slot.starts_at),
    }


# --- waitlist -----------------------------------------------------------------------------------


async def join_waitlist(
    session: AsyncSession, resolved: Resolved, branch_id: str, kind: str
) -> dict[str, Any]:
    application = resolved.application
    allowed = set(scheduling.eligible_branch_ids(application)) | {
        v["branch_id"]
        for v in application.verdicts
        if v["result"] == "not_eligible" and v.get("rule_type") == "shift_coverage"
    }
    if branch_id not in allowed:
        raise Problem(422, "not-eligible", "Not eligible for this branch")
    if application.status not in ("eligible", "not_eligible", "waitlisted"):
        raise Problem(409, "invalid-transition", "Not allowed in the current status")
    if kind == "group_interview" and not await scheduling.interview_branches(
        session, application, [branch_id]
    ):
        raise Problem(410, "opening-closed", "This opening is closed")
    entry = await scheduling.join_waitlist(
        session, application=application, branch_id=branch_id, kind=kind
    )
    ahead = await session.scalar(
        select(WaitlistEntry.id)
        .where(
            WaitlistEntry.branch_id == branch_id,
            WaitlistEntry.kind == kind,
            WaitlistEntry.status == "waiting",
            WaitlistEntry.position < entry.position,
        )
        .limit(1)
    )
    return {"entry_id": entry.id, "status": entry.status, "first_in_line": ahead is None}


async def waitlist_entry(session: AsyncSession, resolved: Resolved) -> WaitlistEntry:
    if resolved.token.purpose == "waitlist" and resolved.ref_id:
        entry = await session.get(WaitlistEntry, resolved.ref_id, with_for_update=True)
    else:
        entry = await session.scalar(
            select(WaitlistEntry)
            .where(
                WaitlistEntry.application_id == resolved.application.id,
                WaitlistEntry.status == "offered",
            )
            .with_for_update()
        )
    if entry is None or entry.application_id != resolved.application.id:
        raise Problem(410, "hold-expired", "The offer is no longer open")
    return entry


async def answer_waitlist(
    session: AsyncSession, platform: Platform, resolved: Resolved, accept: bool
) -> dict[str, Any]:
    entry = await waitlist_entry(session, resolved)
    view = await scheduling.answer_waitlist(
        session,
        platform,
        entry=entry,
        application=resolved.application,
        applicant=resolved.applicant,
        accept=accept,
    )
    await scheduling.after_commit_offers(session, platform)
    return view


# --- pool, self-id, review, withdrawal, transfers -----------------------------------------------


async def set_pool(session: AsyncSession, resolved: Resolved, opt_in: bool) -> dict[str, Any]:
    applicant = resolved.applicant
    retention, _ = await config.read(session, "retention")
    months = getattr(retention, "pool_months", 12)
    applicant.pool_opt_in = opt_in
    applicant.pool_until = (clock.now() + timedelta(days=30 * months)).date() if opt_in else None
    return {"opt_in": applicant.pool_opt_in, "until": applicant.pool_until}


async def self_id(
    session: AsyncSession, resolved: Resolved, data: dict[str, Any]
) -> dict[str, Any]:
    """Voluntary, separate, encrypted; only aggregate fairness reports read it."""
    import json

    application = resolved.application
    payload = {k: v for k, v in data.items() if v is not None}
    row = await session.scalar(select(SelfId).where(SelfId.application_id == application.id))
    sealed = cipher().encrypt(application.tenant_id, json.dumps(payload, sort_keys=True))
    until = (clock.now() + timedelta(days=365)).date()
    if row is None:
        session.add(
            SelfId(
                id=new_id("sid"),
                tenant_id=application.tenant_id,
                application_id=application.id,
                data_enc=sealed,
                consent_ref=f"notice:{application.notice_version}",
                retention_until=until,
            )
        )
    else:
        row.data_enc = sealed
        row.retention_until = until
    return {"saved": True}


async def human_review(
    session: AsyncSession, platform: Platform, resolved: Resolved, reason: str
) -> dict[str, Any]:
    application = resolved.application
    if application.status not in (
        "not_eligible",
        "needs_review",
        "rejected",
        "eligible",
        "waitlisted",
    ):
        raise Problem(409, "invalid-transition", "Not allowed in the current status")
    open_review = await session.scalar(
        select(ReviewRequest).where(
            ReviewRequest.application_id == application.id, ReviewRequest.status == "open"
        )
    )
    if open_review is not None:
        return {"review_id": open_review.id, "status": "open", "due_at": open_review.due_at}
    due = add_business_days(clock.now(), 3)
    row = ReviewRequest(
        id=new_id("rvw"),
        tenant_id=application.tenant_id,
        application_id=application.id,
        reason=reason,
        due_at=due,
    )
    session.add(row)
    session.add(
        Task(
            id=new_id("tsk"),
            tenant_id=application.tenant_id,
            branch_id=application.branch_prefs[0] if application.branch_prefs else None,
            kind="human_review",
            ref=row.id,
            title="متقاضی خواسته یک نفر دوباره بررسی کند",
            assignee_id=None,
            due_at=due,
            data={"application_id": application.id},
        )
    )
    await messaging.notify_staff(
        platform,
        tenant_id=application.tenant_id,
        user_ids=await messaging.hq_users(platform, application.tenant_id),
        template="review_requested",
        data={"review_id": row.id, "application_id": application.id},
        channels=("in_app", "email"),
        key=row.id,
    )
    return {"review_id": row.id, "status": "open", "due_at": due}


async def withdraw(
    session: AsyncSession, platform: Platform, application: Application, reason: str | None
) -> None:
    if application.status in statuses.FINAL_APPLICATION:
        return
    booking = await scheduling.active_booking(session, application.id)
    if booking is not None:
        booking = await session.get(
            Booking, booking.id, with_for_update=True, populate_existing=True
        )
        if booking is not None:
            await scheduling.cancel(
                session, booking=booking, application=application, reason="withdrawn"
            )
    for entry in (
        await session.scalars(
            select(WaitlistEntry).where(
                WaitlistEntry.application_id == application.id,
                WaitlistEntry.status.in_(("waiting", "offered")),
            )
        )
    ).all():
        entry.status = "removed"
        entry.left_reason = "withdrawn"
    for offer in (
        await session.scalars(
            select(Offer).where(
                Offer.application_id == application.id, Offer.status.in_(("draft", "sent"))
            )
        )
    ).all():
        offer.status = "declined" if offer.status == "sent" else "withdrawn"
        offer.decline_reason = "applicant withdrew"
        offer.responded_at = clock.now()
    application.withdrawn_reason = (reason or "candidate")[:40]
    await set_status(session, application, "withdrawn")
    await messaging.cancel_pending(session, ref_id=application.id)
    await scheduling.after_commit_offers(session, platform)


async def answer_transfer(
    session: AsyncSession, platform: Platform, resolved: Resolved, accept: bool
) -> dict[str, Any]:
    application = resolved.application
    offer = application.transfer_offer
    if not offer:
        raise Problem(409, "invalid-transition", "No transfer was proposed")
    application.transfer_offer = None
    if not accept:
        return {"status": "declined"}
    requisition = await session.get(
        Requisition, offer.get("requisition_id") or application.requisition_id
    )
    if requisition is None or requisition.status != "open":
        raise Problem(410, "opening-closed", "This opening is closed")
    if requisition.id == application.requisition_id:
        if offer["branch_id"] not in application.branch_prefs:
            application.branch_prefs = [offer["branch_id"], *application.branch_prefs][:10]
        evaluation = await screening.evaluate_application(
            session, application, requisition, trigger="fix"
        )
        if (
            application.status in ("eligible", "not_eligible", "needs_review")
            and evaluation.status != application.status
        ):
            await set_status(session, application, evaluation.status)
        return {"status": "accepted", "application_id": application.id}
    new = Application(
        id=new_id("app"),
        tenant_id=application.tenant_id,
        applicant_id=application.applicant_id,
        requisition_id=requisition.id,
        branch_prefs=[offer["branch_id"]],
        shift_availability=list(application.shift_availability),
        answers=dict(application.answers),
        source_channel="transfer",
        status="submitted",
        notice_version=application.notice_version,
        consent_ref=application.consent_ref,
    )
    session.add(new)
    await session.flush()
    evaluation = await screening.evaluate_application(session, new, requisition, trigger="submit")
    await set_status(session, new, evaluation.status)
    await withdraw(session, platform, application, "transferred")
    return {"status": "accepted", "application_id": new.id}


# --- data, devices, messages, reports -----------------------------------------------------------


async def same_phone(session: AsyncSession, resolved: Resolved, verification_id: str) -> None:
    e164, _ = await apply.use_verification(session, verification_id)
    if global_phone_key(e164) != resolved.applicant.phone_lookup:
        raise Problem(403, "forbidden", "This code was sent to another number")


async def device(session: AsyncSession, resolved: Resolved, verification_id: str) -> dict[str, Any]:
    await same_phone(session, resolved, verification_id)
    token = await tokens.issue(session, resolved.application, "device")
    return {"device_token": token, "expires_at": clock.now() + tokens.TTL["device"]}


async def message(
    session: AsyncSession,
    platform: Platform,
    application: Application,
    text: str,
    channel: str,
    from_voice: bool,
) -> dict[str, Any]:
    """«Talk to a person»: a thread in the branch inbox; unanswered for a working day → HQ."""
    thread = await session.scalar(
        select(InboxThread).where(
            InboxThread.application_id == application.id,
            InboxThread.status.in_(("open", "answered", "escalated")),
        )
    )
    now = clock.now()
    branch_id = (scheduling.eligible_branch_ids(application) or application.branch_prefs or [""])[0]
    if thread is None:
        thread = InboxThread(
            id=new_id("thr"),
            tenant_id=application.tenant_id,
            branch_id=branch_id,
            application_id=application.id,
            channel=channel,
            sla_due_at=add_business_days(now, 1),
        )
        session.add(thread)
        await session.flush()
    thread.status = "open"
    thread.last_message_at = now
    session.add(
        InboxMessage(
            id=new_id("imsg"),
            tenant_id=application.tenant_id,
            thread_id=thread.id,
            direction="in",
            body=text,
            from_voice=from_voice,
        )
    )
    await messaging.notify_staff(
        platform,
        tenant_id=application.tenant_id,
        user_ids=await messaging.branch_staff(session, branch_id, region=False),
        template="inbox_message",
        data={"thread_id": thread.id},
        channels=("in_app", "push"),
    )
    return {"thread_id": thread.id, "status": thread.status}


async def report(
    session: AsyncSession,
    platform: Platform,
    *,
    slug: str | None,
    opening_id: str | None,
    reason: str,
    details: str,
    verification_id: str | None,
) -> dict[str, Any]:
    if slug:
        opening = await apply.opening_by_slug(session, slug)
    elif opening_id:
        opening = await apply.opening_by_id(session, opening_id)
    else:
        raise Problem(422, "validation-error", "Invalid input", "slug or opening_id is required")
    reporter = None
    if verification_id:
        e164, _ = await apply.use_verification(session, verification_id)
        reporter = global_phone_key(e164)
    row = AbuseReport(
        id=new_id("abr"),
        tenant_id=opening.tenant_id,
        opening_id=opening.id,
        reporter_phone_hash=reporter,
        reason=reason,
        details=details,
    )
    session.add(row)
    admins = [
        m.user_id
        for m in await platform.org_members(opening.tenant_id)
        if m.role in ("owner", "admin")
    ]
    await messaging.notify_staff(
        platform,
        tenant_id=opening.tenant_id,
        user_ids=admins,
        template="abuse_reported",
        data={"opening_id": opening.id, "report_id": row.id, "reason": reason},
        channels=("email", "in_app"),
        key=row.id,
    )
    return {"report_id": row.id, "status": "open"}


async def portal_links(session: AsyncSession, verification_id: str) -> int:
    """Send a fresh portal link for the person's latest application in each organisation."""
    e164, _ = await apply.use_verification(session, verification_id)
    lookup = global_phone_key(e164)
    from sqlalchemy import text

    await session.execute(text("SELECT set_config('app.bypass_rls', 'on', true)"))
    rows = (
        await session.execute(
            select(Applicant.id, Applicant.tenant_id).where(
                Applicant.phone_lookup == lookup, Applicant.anonymized_at.is_(None)
            )
        )
    ).all()
    await session.execute(text("SELECT set_config('app.bypass_rls', 'off', true)"))
    sent = 0
    for applicant_id, tenant_id in rows:
        await bind_tenant(session, tenant_id)
        application = await session.scalar(
            select(Application)
            .where(Application.applicant_id == applicant_id)
            .order_by(Application.applied_at.desc())
        )
        if application is None:
            continue
        token = await tokens.issue(session, application, "portal")
        await messaging.queue(
            session,
            application=application,
            kind="portal_link",
            variables={"portal_url": apply.apply_url(f"/me/{token}")},
            key=f"{application.id}:portal_link:{token[:6]}",
        )
        sent += 1
    return sent


async def _chat_applicants(session: AsyncSession, channel: str, chat_id: str) -> list[Applicant]:
    from sqlalchemy import text

    await session.execute(text("SELECT set_config('app.bypass_rls', 'on', true)"))
    rows = list(
        (
            await session.scalars(
                select(Applicant).where(
                    Applicant.channel_refs.contains([{"channel": channel, "chat_id": chat_id}]),
                    Applicant.anonymized_at.is_(None),
                )
            )
        ).all()
    )
    await session.execute(text("SELECT set_config('app.bypass_rls', 'off', true)"))
    return rows


async def chat_application(
    session: AsyncSession, channel: str, chat_id: str
) -> tuple[Application, str] | None:
    """The bot lost its 24-hour state: find the chat's latest application and a portal token."""
    latest: tuple[Application, str] | None = None
    for applicant in await _chat_applicants(session, channel, chat_id):
        await bind_tenant(session, applicant.tenant_id)
        application = await session.scalar(
            select(Application)
            .where(Application.applicant_id == applicant.id)
            .order_by(Application.applied_at.desc())
        )
        if application is not None and (
            latest is None or application.applied_at > latest[0].applied_at
        ):
            latest = (application, await tokens.issue(session, application, "portal"))
    return latest


async def stop_chat(session: AsyncSession, channel: str, chat_id: str) -> int:
    people = await _chat_applicants(session, channel, chat_id)
    for applicant in people:
        await bind_tenant(session, applicant.tenant_id)
        if channel not in applicant.stopped_channels:
            applicant.stopped_channels = [*applicant.stopped_channels, channel]
    return len(people)


async def resolve_application_token(
    session: AsyncSession, token: str, purposes: tuple[str, ...] = ("portal",), lock: bool = False
) -> Resolved:
    return await tokens.resolve(session, token, purposes, lock=lock)


async def opening_title(session: AsyncSession, application: Application) -> str:
    requisition = await session.get(Requisition, application.requisition_id)
    return requisition.title if requisition else ""


def today() -> date:
    return clock.now().astimezone(TEHRAN).date()
