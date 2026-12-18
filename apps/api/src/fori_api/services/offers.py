"""Job offers and day one (spec §3 "offer and start"): drafts from templates, a reviewed list sent
only by a person allowed by ``offer_policy`` (step-up above 20), acceptance with one tap, expiry,
withdrawal, one extension, and the "did they start?" confirmation that emits
``fori.candidate.started``. Pay is encrypted with the tenant key.
"""

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any

from sqlalchemy import select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from fori_api import clock
from fori_api.access import Access
from fori_api.domain.display import TEHRAN, day_month, local
from fori_api.domain.pay import Pay
from fori_api.domain.shifts import parse_time
from fori_api.domain.text import TEMPLATES, render
from fori_api.errors import Problem
from fori_api.ids import new_id
from fori_api.models.candidates import Applicant, Application
from fori_api.models.decisions import Offer, OfferBatch, OfferTemplate, Replacement
from fori_api.models.hiring import Opening, Requisition
from fori_api.models.org import Branch
from fori_api.models.work import Task
from fori_api.platform import Platform
from fori_api.problems import human_required, invalid_transition
from fori_api.services import config, messaging, requisitions, scheduling, tokens
from fori_api.services.common import cipher, get
from fori_api.services.events import audit, publish
from fori_api.services.lifecycle import set_status
from fori_api.settings import get_settings
from fori_common.persian import to_persian_digits

MAX_BATCH = 100
STEP_UP_ABOVE = 20
DRAFTABLE = ("interviewed", "trial", "on_hold")


def pay_of(offer: Offer) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(cipher().decrypt(offer.tenant_id, offer.pay_enc))
    return data


def _pay(pay: dict[str, Any]) -> Pay:
    return Pay(
        min=int(pay["min"]),
        max=pay.get("max"),
        period=pay["period"],
        insurance=bool(pay.get("insurance")),
    )


def pay_kept(offer: Offer) -> Pay:
    return _pay(pay_of(offer))


def pay_display(pay: dict[str, Any]) -> str:
    return _pay(pay).display()


def shift_label(shift: dict[str, Any]) -> str:
    text = f"{shift.get('name', '')} {shift.get('start', '')} تا {shift.get('end', '')}".strip()
    return to_persian_digits(text)


async def branch_for(session: AsyncSession, application: Application) -> str:
    """The branch where the person was seen: their last attended booking, else first eligible."""
    from fori_api.models.scheduling import Booking, Slot

    row = await session.execute(
        select(Slot.branch_id)
        .join(Booking, Booking.slot_id == Slot.id)
        .where(Booking.application_id == application.id, Booking.status == "attended")
        .order_by(Booking.checked_in_at.desc())
    )
    found = row.scalars().first()
    if found:
        return str(found)
    eligible = scheduling.eligible_branch_ids(application)
    return (eligible or application.branch_prefs)[0]


async def default_template(session: AsyncSession) -> OfferTemplate | None:
    return await session.scalar(
        select(OfferTemplate)
        .where(OfferTemplate.is_default.is_(True))
        .order_by(OfferTemplate.created_at)
    )


async def draft(
    session: AsyncSession,
    who: Access,
    *,
    application: Application,
    template_id: str | None = None,
    shift_key: str | None = None,
    pay: dict[str, Any] | None = None,
    start_date: date | None = None,
    response_hours: int | None = None,
    contract_type: str | None = None,
    branch_id: str | None = None,
) -> Offer:
    """``branch_id`` names another branch of the requisition that the person agreed to."""
    if application.status not in DRAFTABLE or application.pending_outcome:
        raise invalid_transition(application.status, "offer draft")
    live = await session.scalar(
        select(Offer.id).where(
            Offer.application_id == application.id, Offer.status.in_(("draft", "sent", "accepted"))
        )
    )
    if live is not None:
        raise Problem(409, "conflict", "A live offer already exists", offer_id=live)
    requisition = await get(session, Requisition, application.requisition_id)
    branch_id = branch_id or await branch_for(session, application)
    who.require("branch_manager", branch_id)
    opening = await session.scalar(
        select(Opening).where(
            Opening.requisition_id == requisition.id, Opening.branch_id == branch_id
        )
    )
    if opening is None:
        raise Problem(409, "conflict", "No opening for this branch")
    template = (
        await get(session, OfferTemplate, template_id)
        if template_id
        else await default_template(session)
    )
    settings = await config.effective(session, branch_id)
    shifts = {s["key"]: s for s in requisition.shifts}
    preferred = [k for k in application.shift_availability if k in shifts]
    key = shift_key or (preferred[0] if preferred else next(iter(shifts)))
    if key not in shifts:
        raise Problem(422, "validation-error", "Unknown shift", shift=key)
    pay_value = pay or {k: requisition.pay.get(k) for k in ("min", "max", "period", "insurance")}
    earliest = application.answers.get("earliest_start")
    start = start_date or (
        max(date.fromisoformat(earliest), clock.now().date() + timedelta(days=1))
        if earliest
        else clock.now().date() + timedelta(days=3)
    )
    offer = Offer(
        id=new_id("ofr"),
        tenant_id=application.tenant_id,
        application_id=application.id,
        branch_id=branch_id,
        opening_id=opening.id,
        template_id=template.id if template else None,
        role_title=requisition.title,
        shift=shifts[key],
        pay_enc=cipher().encrypt(application.tenant_id, json.dumps(pay_value)),
        contract_type=contract_type
        or (template.contract_type if template else requisition.employment_type),
        start_date=start,
        response_hours=response_hours
        or (template.response_hours if template else settings.scheduling.offer_response_hours),
        status="draft",
        created_by=who.user_id,
    )
    session.add(offer)
    await session.flush()
    return offer


def may_send(who: Access, branch_id: str, policy: str) -> bool:
    """``offer_policy``: ``branch_manager`` (that branch's manager and above) or ``hq_only``."""
    if policy == "hq_only":
        return who.is_hq
    return who.can("branch_manager", branch_id)


async def view(session: AsyncSession, offer: Offer, *, staff: bool = True) -> dict[str, Any]:
    application = await session.get(Application, offer.application_id)
    applicant = await session.get(Applicant, application.applicant_id) if application else None
    branch = await session.get(Branch, offer.branch_id)
    pay = pay_of(offer)
    first_name = applicant.name.split(" ")[0] if applicant and applicant.name else ""
    phone_tail = ""
    if staff and applicant is not None and applicant.phone_enc:
        phone = cipher().decrypt(applicant.tenant_id, applicant.phone_enc)
        phone_tail = phone[-4:]
    return {
        "id": offer.id,
        "application_id": offer.application_id,
        "applicant": {"first_name": first_name, "phone_last4": phone_tail} if staff else None,
        "branch": {"id": offer.branch_id, "name": branch.name if branch else ""},
        "opening_id": offer.opening_id,
        "role_title": offer.role_title,
        "shift": offer.shift,
        "shift_label": shift_label(offer.shift),
        "pay": {
            "min": {"amount": int(pay["min"]), "currency": "IRR"},
            "max": {"amount": int(pay["max"]), "currency": "IRR"} if pay.get("max") else None,
            "period": pay["period"],
            "insurance": bool(pay.get("insurance")),
            "display": pay_display(pay),
        },
        "contract_type": offer.contract_type,
        "start_date": offer.start_date,
        "start_display": day_month(offer.start_date),
        "response_hours": offer.response_hours,
        "expires_at": offer.expires_at,
        "status": offer.status,
        "sent_by": offer.sent_by,
        "sent_at": offer.sent_at,
        "channels": offer.channels,
        "accepted_at": offer.accepted_at,
        "start_status": offer.start_status,
        "start_confirmed_at": offer.start_confirmed_at,
        "extended": offer.extended,
        "batch_id": offer.batch_id,
        "decline_reason": offer.decline_reason if staff else None,
        "version": offer.version,
    }


def contact_channels(applicant: Applicant) -> list[str]:
    if applicant.anonymized_at is not None:
        return []
    channels = {ref["channel"] for ref in messaging.bot_channels(applicant) if ref.get("chat_id")}
    if applicant.phone_enc and "sms" not in (applicant.stopped_channels or []):
        channels.add("sms")
    return [channel for channel in ("sms", *messaging.BOT_CHANNELS) if channel in channels]


def _offer_variables(
    offer: Offer, branch: str, *, url: str, deadline_at: datetime
) -> dict[str, str]:
    deadline = local(deadline_at)
    return {
        "role": offer.role_title,
        "branch": branch,
        "shift": shift_label(offer.shift),
        "pay": pay_display(pay_of(offer)),
        "start": day_month(offer.start_date),
        "deadline": f"{day_month(deadline.date())} ساعت {deadline:%H:%M}",
        "offer_url": url,
    }


@dataclass(frozen=True)
class Review:
    preview: dict[str, Any]
    sender: str
    template: str


async def reviews(
    session: AsyncSession,
    platform: Platform,
    rows: Sequence[Offer],
    *,
    lock: bool = False,
    batch: OfferBatch | None = None,
) -> dict[str, Review]:
    """Preview the actual template. Issue the private link only on a confirmed send."""
    if not rows:
        return {}
    sender = await messaging.sender_name(session, platform, rows[0].tenant_id)
    stmt = (
        select(Application, Applicant, Branch, Offer)
        .join(Applicant, Application.applicant_id == Applicant.id)
        .join(Offer, Application.id == Offer.application_id)
        .join(Branch, Branch.id == Offer.branch_id)
        .where(Offer.id.in_([r.id for r in rows]))
        .order_by(Application.id)
    )
    if lock:
        stmt = stmt.with_for_update(of=(Application, Applicant))
    templates: dict[str | None, str] = {}
    output: dict[str, Review] = {}
    for application, applicant, branch, offer in (await session.execute(stmt)).all():
        branch_id = application.branch_prefs[0] if application.branch_prefs else None
        if branch_id not in templates:
            settings = await config.effective(session, branch_id)
            templates[branch_id] = settings.templates.get("offer") or TEMPLATES["offer"]
        template = templates[branch_id]
        values = _offer_variables(
            offer,
            branch.name,
            url="[پیوند اختصاصی]",
            deadline_at=clock.now() + timedelta(hours=offer.response_hours),
        )
        values["sender"] = sender
        channels = contact_channels(applicant)
        if batch:
            channels = [channel for channel in channels if channel in batch.channels]
        notice = application.notice_version if application.consent_ref else ""
        available = (
            offer.status == "draft"
            and application.status in DRAFTABLE
            and not application.pending_outcome
        )
        state = {
            "id": offer.id,
            "version": offer.version,
            "active": available,
            "batch": batch.id if batch else None,
            "values": {k: v for k, v in values.items() if k != "deadline"},
            "response_hours": offer.response_hours,
            "template": template,
            "notice": notice,
            "channels": channels,
            "recipient": applicant.phone_hash,
            "bots": messaging.bot_channels(applicant),
        }
        output[offer.id] = Review(
            preview={
                "text": render("offer", values, template),
                "notice": notice or None,
                "channels": channels,
                "available": available,
                "response_hours": offer.response_hours,
                "revision": hashlib.sha256(json.dumps(state, sort_keys=True).encode()).hexdigest(),
            },
            sender=sender,
            template=template,
        )
    return output


async def send(
    session: AsyncSession,
    platform: Platform,
    who: Access,
    *,
    offer_ids: list[str],
    channels: list[str],
    expected_count: int,
    step_up_otp_id: str | None,
    step_up_code: str | None,
    batch: OfferBatch | None = None,
    reviewed: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Send a reviewed list. Only a person; the list must be exactly what they reviewed."""
    if not who.principal.is_human:
        raise human_required()
    ids = list(dict.fromkeys(offer_ids))
    if len(ids) != expected_count:
        raise Problem(409, "list-changed", "The list changed since it was reviewed", count=len(ids))
    if len(ids) > MAX_BATCH:
        raise Problem(422, "validation-error", "Invalid input", f"At most {MAX_BATCH} offers")
    step_up_ref = None
    if len(ids) > STEP_UP_ABOVE:
        if not (step_up_otp_id and step_up_code):
            challenge = await platform.send_otp(
                destination=f"user:{who.user_id}",
                purpose="fori_offer_step_up",
                binding=batch.id if batch else ids[0],
                org_id=who.tenant_id,
            )
            raise Problem(
                403,
                "step-up-required",
                "Step-up verification required",
                step_up_otp_id=challenge.id,
                count=len(ids),
            )
        step_up_ref = await platform.verify_otp(otp_id=step_up_otp_id, code=step_up_code)
        if step_up_ref is None:
            raise Problem(422, "otp-invalid", "Invalid or expired code")
    rows = (
        await session.scalars(
            select(Offer).where(Offer.id.in_(ids)).order_by(Offer.id).with_for_update()
        )
    ).all()
    if len(rows) != len(ids):
        raise Problem(409, "list-changed", "The list changed since it was reviewed")
    policy = (await config.effective(session)).offer_policy.sender
    for offer in rows:
        if not may_send(who, offer.branch_id, policy):
            raise Problem(
                403,
                "offer-policy-denied" if policy == "hq_only" else "branch-scope-denied",
                "Not allowed to send this offer",
                offer_id=offer.id,
            )
    snapshots = await reviews(session, platform, rows, lock=True, batch=batch)
    if reviewed is not None and set(reviewed) != set(ids):
        raise Problem(409, "list-changed", "Review the selected offers again")
    delivery: dict[str, list[str]] = {}
    for row in rows:
        snapshot = snapshots.get(row.id)
        if snapshot is None:
            raise Problem(409, "list-changed", "Review the selected offers again")
        preview = snapshot.preview
        if reviewed is not None and (
            reviewed[row.id] != preview["revision"] or not preview["available"]
        ):
            raise Problem(409, "list-changed", "Review the selected offers again")
        delivery[row.id] = [c for c in preview["channels"] if c in channels]
        if preview["available"] and (not preview["notice"] or not delivery[row.id]):
            raise Problem(
                409, "offer-contact-unavailable", "Check contact permission before sending"
            )
    now = clock.now()
    batch = batch or OfferBatch(
        id=new_id("ofb"),
        tenant_id=who.tenant_id,
        offer_ids=ids,
        channels=channels,
        created_by_type="user",
        created_by_id=who.user_id,
    )
    if batch not in session:
        session.add(batch)
    sent, skipped = [], []
    for offer in sorted(rows, key=lambda o: ids.index(o.id)):
        if offer.status != "draft":
            skipped.append(
                {"offer_id": offer.id, "reason": "invalid-transition", "status": offer.status}
            )
            continue
        application = await get(session, Application, offer.application_id, lock=True)
        if application.status not in DRAFTABLE or application.pending_outcome:
            skipped.append(
                {"offer_id": offer.id, "reason": "invalid-transition", "status": application.status}
            )
            continue
        offer.status = "sent"
        offer.sent_by = who.user_id
        offer.sent_at = now
        offer.expires_at = now + timedelta(hours=offer.response_hours)
        offer.channels = delivery[offer.id]
        offer.batch_id = batch.id
        offer.version += 1
        await set_status(session, application, "offered")
        await _message_offer(session, application, offer, review=snapshots[offer.id])
        audit(
            session,
            who.principal,
            tenant_id=who.tenant_id,
            action="offer.sent",
            target=offer.id,
            details={"batch_id": batch.id},
        )
        sent.append({"offer_id": offer.id, "status": "sent", "expires_at": offer.expires_at})
    batch.status = "sent"
    batch.sent_by = who.user_id
    batch.sent_at = now
    batch.step_up_ref = step_up_ref
    return {"batch_id": batch.id, "sent_by": who.user_id, "sent": sent, "skipped": skipped}


async def _message_offer(
    session: AsyncSession, application: Application, offer: Offer, *, review: Review | None = None
) -> None:
    branch = await session.get(Branch, offer.branch_id)
    token = await tokens.issue(
        session,
        application,
        "offer",
        ref_id=offer.id,
        expires_at=(offer.expires_at or clock.now()) + timedelta(days=7),
    )
    url = scheduling.apply_url(f"/o/{token}")
    variables = _offer_variables(
        offer, branch.name if branch else "", url=url, deadline_at=offer.expires_at or clock.now()
    )
    buttons = [
        [
            {"text": "قبول می‌کنم", "data": f"o:{token}:accept"},
            {"text": "نه، ممنون", "data": f"o:{token}:decline"},
        ]
    ]
    await messaging.queue(
        session,
        application=application,
        kind="offer",
        channels=offer.channels,
        reviewed_message={"sender": review.sender, "template": review.template} if review else None,
        variables=variables,
        key=f"{offer.id}:offer:{offer.version}",
        ref_id=offer.id,
        buttons=buttons,
    )
    if offer.expires_at and offer.expires_at - timedelta(hours=12) > clock.now():
        await messaging.queue(
            session,
            application=application,
            kind="offer_reminder",
            channels=offer.channels,
            variables={"deadline": variables["deadline"], "offer_url": url},
            key=f"{offer.id}:offer_reminder:{offer.version}",
            ref_id=offer.id,
            due_at=offer.expires_at - timedelta(hours=12),
            deadline=offer.expires_at,
            buttons=buttons,
        )


async def accept(session: AsyncSession, platform: Platform, offer: Offer) -> dict[str, Any]:
    """One tap: hired. ``filled_count`` grows atomically; overfill makes an HQ task, never a no."""
    now = clock.now()
    if offer.status == "accepted":
        return {"status": "accepted"}
    if offer.status != "sent":
        raise invalid_transition(offer.status, "accepted")
    if offer.expires_at is not None and offer.expires_at <= now:
        await expire(session, platform, offer)
        raise Problem(410, "hold-expired", "This offer has expired")
    application = await get(session, Application, offer.application_id, lock=True)
    applicant = await get(session, Applicant, application.applicant_id)
    offer.status = "accepted"
    offer.accepted_at = now
    offer.responded_at = now
    offer.version += 1
    await messaging.cancel_pending(session, ref_id=offer.id, kinds=["offer", "offer_reminder"])
    await set_status(session, application, "hired")
    filled = (
        await session.execute(
            update(Opening)
            .where(Opening.id == offer.opening_id)
            .values(filled_count=Opening.filled_count + 1, version=Opening.version + 1)
            .returning(Opening.filled_count, Opening.headcount)
        )
    ).one()
    opening = await get(session, Opening, offer.opening_id)
    await session.refresh(opening)
    if filled[0] > filled[1]:
        session.add(
            scheduling.new_task(
                tenant_id=offer.tenant_id,
                branch_id=offer.branch_id,
                kind="resolve_conflict",
                ref=opening.id,
                title="بیشتر از تعداد خواسته‌شده استخدام شد؛ تعداد نفر شعبه را دوباره بررسی کنید",
                due_in=timedelta(days=1),
                data={"filled_count": filled[0], "headcount": filled[1]},
            )
        )
    requisition = await get(session, Requisition, opening.requisition_id, lock=True)
    await requisitions.after_fill(session, platform, requisition, opening)
    await hand_over(session, platform, offer=offer, application=application, applicant=applicant)
    publish(
        session,
        "fori.candidate.hired",
        tenant_id=offer.tenant_id,
        application_id=application.id,
        applicant_id=applicant.id,
        hire_ref={"product": "fori", "ref_id": application.id},
        opening_id=offer.opening_id,
        branch_id=offer.branch_id,
        offer_id=offer.id,
        source=application.source_channel,
        resana_user_id=applicant.resana_user_id,
        hired_at=now,
    )
    start_noon = datetime.combine(offer.start_date, time(12, 0), TEHRAN)
    session.add(
        Task(
            id=new_id("tsk"),
            tenant_id=offer.tenant_id,
            branch_id=offer.branch_id,
            kind="confirm_start",
            ref=offer.id,
            title="روز شروع: سر کار آمد؟",
            due_at=max(start_noon, now + timedelta(hours=1)),
            data={"application_id": application.id, "start_date": offer.start_date.isoformat()},
        )
    )
    staff = await messaging.branch_staff(session, offer.branch_id)
    session.info.setdefault("staff_notes", []).append(
        ("offer_accepted", staff, {"offer_id": offer.id, "opening_id": offer.opening_id})
    )
    return {"status": "accepted", "start_date": offer.start_date}


async def hand_over(
    session: AsyncSession,
    platform: Platform,
    *,
    offer: Offer,
    application: Application,
    applicant: Applicant,
) -> None:
    """The hire record an onboarding product reads (README "Part of the Resana hire stack"):
    the person's consent to the hand-over (accepted with the offer) as a Core grant on
    ``hire:fori:<application>``, then the sealed record at ``PUT /hires/<application>``."""
    phone = cipher().decrypt(applicant.tenant_id, applicant.phone_enc)
    if application.grant_id is None:
        application.grant_id = await platform.create_grant(
            subject=f"hire:fori:{application.id}",
            contact=phone,
            audience=f"org:{offer.tenant_id}",
            purpose=get_settings().hire_handover_purpose,
            data=["name", "phone", "branch", "role", "shift", "start_date"],
            org_id=offer.tenant_id,
        )
    branch = await session.get(Branch, offer.branch_id)
    await platform.put_hire(
        ref_id=application.id,
        org_id=offer.tenant_id,
        record={
            "name": applicant.name,
            "mobile": phone,
            "position_title": offer.role_title,
            "start_date": offer.start_date.isoformat(),
            "department": branch.name if branch else None,
            "employment_type": offer.contract_type,
            "resana_user_id": applicant.resana_user_id,
            "consent_grant_id": application.grant_id,
        },
    )


async def decline(session: AsyncSession, offer: Offer, reason: str | None) -> dict[str, Any]:
    if offer.status == "declined":
        return {"status": "declined"}
    if offer.status != "sent":
        raise invalid_transition(offer.status, "declined")
    application = await get(session, Application, offer.application_id, lock=True)
    offer.status = "declined"
    offer.decline_reason = (reason or "")[:200] or None
    offer.responded_at = clock.now()
    offer.version += 1
    await messaging.cancel_pending(session, ref_id=offer.id, kinds=["offer", "offer_reminder"])
    await set_status(session, application, "on_hold")
    staff = await messaging.branch_staff(session, offer.branch_id)
    session.info.setdefault("staff_notes", []).append(
        ("offer_declined", staff, {"offer_id": offer.id})
    )
    await after_loss(session, offer, "declined")
    return {"status": "declined"}


async def expire(session: AsyncSession, platform: Platform, offer: Offer) -> None:
    if offer.status != "sent":
        return
    application = await get(session, Application, offer.application_id, lock=True)
    offer.status = "expired"
    offer.version += 1
    if application.status == "offered":
        await set_status(session, application, "on_hold")
    await after_loss(session, offer, "expired")
    await messaging.notify_staff(
        platform,
        tenant_id=offer.tenant_id,
        user_ids=await messaging.branch_staff(session, offer.branch_id),
        template="offer_expired",
        data={"offer_id": offer.id},
    )


async def withdraw(session: AsyncSession, offer: Offer) -> None:
    if offer.status == "draft":
        offer.status = "withdrawn"
        offer.version += 1
        return
    if offer.status != "sent":
        raise invalid_transition(offer.status, "withdrawn")
    application = await get(session, Application, offer.application_id, lock=True)
    offer.status = "withdrawn"
    offer.version += 1
    await messaging.cancel_pending(session, ref_id=offer.id, kinds=["offer", "offer_reminder"])
    await set_status(session, application, "on_hold")
    branch = await session.get(Branch, offer.branch_id)
    portal = await tokens.issue(session, application, "portal")
    await messaging.queue(
        session,
        application=application,
        kind="offer_withdrawn",
        variables={
            "role": offer.role_title,
            "branch": branch.name if branch else "",
            "portal_url": scheduling.apply_url(f"/me/{portal}"),
        },
        key=f"{offer.id}:withdrawn",
        ref_id=offer.id,
    )


async def extend(session: AsyncSession, offer: Offer, hours: int | None) -> None:
    if offer.status != "sent":
        raise invalid_transition(offer.status, "extended")
    if offer.extended:
        raise Problem(409, "invalid-transition", "An offer can be extended once")
    application = await get(session, Application, offer.application_id)
    await messaging.cancel_pending(session, ref_id=offer.id, kinds=["offer", "offer_reminder"])
    offer.expires_at = (offer.expires_at or clock.now()) + timedelta(
        hours=hours or offer.response_hours
    )
    offer.extended = True
    offer.version += 1
    await _message_offer(session, application, offer)


async def confirm_start(session: AsyncSession, offer: Offer, *, started: bool, who: Access) -> None:
    if offer.status != "accepted":
        raise invalid_transition(offer.status, "start confirmed")
    if offer.start_status != "pending":
        raise Problem(
            409, "invalid-transition", "Already confirmed", start_status=offer.start_status
        )
    now = clock.now()
    application = await get(session, Application, offer.application_id)
    offer.start_status = "started" if started else "no_start"
    offer.start_confirmed_at = now
    offer.version += 1
    for task in (
        await session.scalars(
            select(Task).where(
                Task.ref == offer.id, Task.kind == "confirm_start", Task.status != "done"
            )
        )
    ).all():
        task.status = "done"
        task.completed_by = who.user_id
        task.completed_at = now
    publish(
        session,
        "fori.candidate.started",
        tenant_id=offer.tenant_id,
        application_id=application.id,
        applicant_id=application.applicant_id,
        offer_id=offer.id,
        opening_id=offer.opening_id,
        branch_id=offer.branch_id,
        outcome=offer.start_status,
        confirmed_at=now,
    )
    if not started:
        session.add(
            scheduling.new_task(
                tenant_id=offer.tenant_id,
                branch_id=offer.branch_id,
                kind="reopen_headcount",
                ref=offer.opening_id,
                title="سر کار نیامد: جای خالی را دوباره پر کنید",
                due_in=timedelta(days=1),
                data={"offer_id": offer.id},
            )
        )
        await after_loss(session, offer, "no_start")


async def after_loss(session: AsyncSession, offer: Offer, reason: str) -> None:
    """Open the search for another person (``replacements``), unless the branch turned it off.

    Only the search is opened: whom to ask, and sending it, stays with a person.
    """
    settings = await config.effective(session, offer.branch_id)
    if not settings.scheduling.replacement_search:
        return
    await session.execute(
        insert(Replacement)
        .values(
            id=new_id("rpl"),
            tenant_id=offer.tenant_id,
            opening_id=offer.opening_id,
            branch_id=offer.branch_id,
            offer_id=offer.id,
            reason=reason,
            shift_key=offer.shift["key"],
            start_date=offer.start_date,
            # the seat of a person who had accepted is counted as filled until a person frees it
            seat_free=reason != "no_start",
        )
        .on_conflict_do_nothing(
            index_elements=["offer_id"], index_where=text("offer_id IS NOT NULL")
        )
    )


async def resolve_offer(session: AsyncSession, resolved: tokens.Resolved) -> Offer:
    if resolved.token.purpose == "offer" and resolved.ref_id:
        offer = await session.get(Offer, resolved.ref_id, with_for_update=True)
    else:
        offer = await session.scalar(
            select(Offer)
            .where(
                Offer.application_id == resolved.application.id,
                Offer.status.in_(("sent", "accepted")),
            )
            .with_for_update()
        )
    if offer is None or offer.application_id != resolved.application.id or offer.status == "draft":
        raise Problem(404, "not-found", "No offer")
    return offer


def parse_clock(value: str) -> str:
    t = parse_time(value)
    return f"{t.hour:02d}:{t.minute:02d}"
