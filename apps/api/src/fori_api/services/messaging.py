"""Applicant messages and staff notifications (spec §3 "notifications").

Every message to an applicant goes through the durable ``scheduled_messages`` queue with a
deterministic idempotency key (``<booking or offer id>:<kind>``): the request that causes it only
queues it, ``fori-scheduler`` sends it within seconds. That keeps bookings fast when Core ``comms``
is slow, lets a cancelled booking delete its reminders before they go, and moves scheduled messages
out of quiet hours (or drops them when they no longer make sense). Replies to the applicant's own
action (receipt, booking confirmation, portal link) ignore quiet hours.

Channels: SMS is the backbone; Bale/Telegram are used when the applicant started the Fori bot and
did not stop it. When the month's SMS quota is spent and the wallet is empty, codes and booking
confirmations continue up to 10 % over the quota, reminders go by bot only, and a booking nobody
can reach gets the "call the applicant" flag and a task for the branch.
"""

from collections.abc import Iterable
from datetime import datetime, timedelta
from typing import Any, Literal

import structlog
from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from fori_api import clock
from fori_api.db import SessionMaker, one_at_a_time, system_session, tenant_session
from fori_api.domain import quiet_hours
from fori_api.domain.text import render
from fori_api.errors import Problem
from fori_api.ids import new_id
from fori_api.models.candidates import Applicant, Application
from fori_api.models.org import Branch, StaffAssignment
from fori_api.models.scheduling import Booking, ScheduledMessage, Slot
from fori_api.models.work import Task, UsageRecord
from fori_api.platform import Platform
from fori_api.platform.models import Notification, Recipient
from fori_api.services import config, installs
from fori_api.services.common import cipher, jalali_month

log = structlog.get_logger()

type Policy = Literal["both", "bot_first", "sms", "origin"]

# how each kind reaches the applicant (spec §3 notifications table)
POLICY: dict[str, Policy] = {
    "ack": "origin",
    "booked": "both",
    "confirm_24h": "bot_first",
    "reminder_2h": "bot_first",
    "waitlist_offer": "both",
    "slot_cancelled": "both",
    "no_show": "sms",
    "doc_request": "both",
    "offer": "both",
    "offer_reminder": "both",
    "outcome": "bot_first",
    "portal_link": "sms",
    "review_answer": "sms",
    "inbox_reply": "origin",
    "data_request": "sms",
    "waitlist_left": "sms",
    "move_offer": "both",
    "transfer_offer": "both",
    "offer_withdrawn": "both",
    "invite_to_book": "both",
    "pool_renewal": "sms",
    "replacement": "both",
}
# scheduled messages respect quiet hours; direct replies to the applicant's own action do not
QUIET_KINDS = {
    "confirm_24h",
    "reminder_2h",
    "waitlist_offer",
    "no_show",
    "doc_request",
    "offer_reminder",
    "outcome",
    "slot_cancelled",
    "waitlist_left",
    "move_offer",
    "transfer_offer",
    "offer_withdrawn",
    "invite_to_book",
    "pool_renewal",
    "replacement",
}
# still sent by SMS up to 10 % over a spent quota (spec §3 quotas)
CRITICAL_SMS = {"booked", "ack", "portal_link", "data_request"}
MAX_ATTEMPTS = 5
BOT_CHANNELS = ("bale", "telegram")


async def queue(
    session: AsyncSession,
    *,
    application: Application,
    kind: str,
    variables: dict[str, Any],
    key: str,
    due_at: datetime | None = None,
    deadline: datetime | None = None,
    ref_id: str | None = None,
    buttons: list[list[dict[str, str]]] | None = None,
    channel: str | None = None,
    channels: list[str] | None = None,
    reviewed_message: dict[str, str] | None = None,
) -> str:
    """Queue one message; the same ``key`` twice is a no-op (returns the first message's id)."""
    now = clock.now()
    due = due_at or now
    message_id = new_id("msg")
    result = await session.execute(
        insert(ScheduledMessage)
        .values(
            id=message_id,
            tenant_id=application.tenant_id,
            kind=kind,
            application_id=application.id,
            ref_id=ref_id,
            due_at=due,
            deadline=deadline or due + timedelta(days=1),
            status="pending",
            idempotency_key=key,
            attempts=0,
            data={
                "variables": variables,
                "buttons": buttons or [],
                "channel": channel,
                **({"channels": channels} if channels is not None else {}),
                **({"reviewed_message": reviewed_message} if reviewed_message else {}),
            },
        )
        .on_conflict_do_nothing(index_elements=["idempotency_key"])
        .returning(ScheduledMessage.id)
    )
    inserted = result.scalar_one_or_none()
    if inserted is not None:
        return inserted
    existing = await session.scalar(
        select(ScheduledMessage.id).where(ScheduledMessage.idempotency_key == key)
    )
    return existing or message_id


async def cancel_pending(
    session: AsyncSession, *, ref_id: str, kinds: Iterable[str] | None = None
) -> int:
    stmt = (
        update(ScheduledMessage)
        .where(
            ScheduledMessage.ref_id == ref_id,
            ScheduledMessage.status.in_(("pending", "suspended")),
        )
        .values(status="cancelled")
    )
    if kinds is not None:
        stmt = stmt.where(ScheduledMessage.kind.in_(list(kinds)))
    result = await session.execute(stmt)
    return int(getattr(result, "rowcount", 0) or 0)


async def sender_name(session: AsyncSession, platform: Platform, tenant_id: str) -> str:
    apply, _ = await config.read(session, "apply")
    name = getattr(apply, "sender_name", None)
    if name:
        return f"فوری — {name}"
    profile = await platform.org_profile(tenant_id)
    label = "" if profile.get("verified") else " (تأییدنشده)"
    return f"فوری — {profile.get('name') or 'کارفرما'}{label}"


async def _sms_budget(
    session: AsyncSession, platform: Platform, tenant_id: str
) -> tuple[int, int, bool]:
    """(included per month or -1, used this month, wallet has credit)."""
    plan = await platform.entitlements(tenant_id)
    used = await session.scalar(
        select(func.coalesce(func.sum(UsageRecord.quantity), 0)).where(
            UsageRecord.metric == "sms", UsageRecord.period == jalali_month()
        )
    )
    return plan.limits.get("sms_included", -1), int(used or 0), plan.has("sms_wallet")


def sms_allowed(kind: str, included: int, used: int, wallet: bool) -> bool:
    if included < 0 or wallet or used < included:
        return True
    return kind in CRITICAL_SMS and used < included * 1.1


async def record_sms(session: AsyncSession, tenant_id: str, quantity: int = 1) -> None:
    await session.execute(
        insert(UsageRecord)
        .values(
            id=new_id("use"),
            tenant_id=tenant_id,
            metric="sms",
            period=jalali_month(),
            subject="",
            quantity=quantity,
            reported=False,
        )
        .on_conflict_do_update(
            constraint="uq_usage_records",
            set_={"quantity": UsageRecord.quantity + quantity, "reported": False},
        )
    )


def bot_channels(applicant: Applicant) -> list[dict[str, str]]:
    stopped = set(applicant.stopped_channels or [])
    return [
        ref
        for ref in applicant.channel_refs or []
        if ref.get("channel") in BOT_CHANNELS and ref.get("channel") not in stopped
    ]


async def flag_call(
    session: AsyncSession, application: Application, booking_id: str | None, reason: str
) -> None:
    """Nobody could be reached: mark the booking and give the branch a "call" task."""
    branch_id = None
    if booking_id:
        booking = await session.get(Booking, booking_id)
        if booking is not None:
            booking.call_flag = True
            slot = await session.get(Slot, booking.slot_id)
            branch_id = slot.branch_id if slot else None
    if branch_id is None and application.branch_prefs:
        branch_id = application.branch_prefs[0]
    exists = await session.scalar(
        select(Task.id).where(
            Task.kind == "call_applicant",
            Task.ref == application.id,
            Task.status.in_(("open", "snoozed")),
            Task.branch_id == branch_id,
            Task.data["booking_id"].astext == booking_id,
        )
    )
    if exists is None:
        session.add(
            Task(
                id=new_id("tsk"),
                tenant_id=application.tenant_id,
                branch_id=branch_id,
                kind="call_applicant",
                ref=application.id,
                title="تماس با متقاضی (پیام به او نرسید)",
                due_at=clock.now() + timedelta(hours=2),
                data={"reason": reason, "booking_id": booking_id},
            )
        )


async def _deliver(
    session: AsyncSession,
    platform: Platform,
    message: ScheduledMessage,
    application: Application,
    applicant: Applicant,
    settings: config.Effective,
) -> dict[str, str]:
    """Send one message by its channel policy; returns {channel: provider message id}."""
    reviewed = message.data.get("reviewed_message") or {}
    variables = {
        **message.data.get("variables", {}),
        "sender": reviewed.get("sender") or await sender_name(session, platform, message.tenant_id),
    }
    text = render(
        message.kind, variables, reviewed.get("template") or settings.templates.get(message.kind)
    )
    policy = POLICY.get(message.kind, "sms")
    bots = bot_channels(applicant)
    permitted = message.data.get("channels")
    if permitted is not None:
        bots = [ref for ref in bots if ref["channel"] in permitted and ref.get("chat_id")]
    thread_channel = message.data.get("channel")
    if policy == "origin":
        origin = thread_channel or (
            "bot" if application.source_channel == "bot" and bots else "sms"
        )
        policy = "bot_first" if origin in ("bot", *BOT_CHANNELS) else "sms"
    use_bot = bool(bots) and policy in ("both", "bot_first")
    use_sms = policy in ("both", "sms") or (policy == "bot_first" and not bots)
    if "sms" in (applicant.stopped_channels or []) or (
        permitted is not None and "sms" not in permitted
    ):
        use_sms = False
    sent: dict[str, str] = {}
    if use_sms:
        # the count is taken again only when the SMS before this one is counted
        await one_at_a_time(session, f"fori-sms:{message.tenant_id}")
        included, used, wallet = await _sms_budget(session, platform, message.tenant_id)
        if sms_allowed(message.kind, included, used, wallet):
            phone = cipher().decrypt(message.tenant_id, applicant.phone_enc)
            sent["sms"] = await platform.notify(
                Notification(
                    recipient=Recipient(phone=phone),
                    template=f"fori.{message.kind}",
                    data={"text": text, "application_id": application.id},
                    channels=["sms"],
                    org_id=message.tenant_id,
                    respect_quiet_hours=False,  # already applied here
                    idempotency_key=f"{message.idempotency_key}:sms",
                )
            )
            await record_sms(session, message.tenant_id)
        elif bots:
            use_bot = True
    if use_bot:
        for ref in bots:
            sent[ref["channel"]] = await platform.send_message(
                channel=ref["channel"],
                chat_id=ref["chat_id"],
                text=text,
                buttons=message.data.get("buttons") or None,
                org_id=message.tenant_id,
            )
    return sent


async def _process(
    sessionmaker: SessionMaker, platform: Platform, message_id: str, tenant_id: str
) -> str:
    now = clock.now()
    async with tenant_session(sessionmaker, tenant_id) as session:
        message = await session.scalar(
            select(ScheduledMessage)
            .where(ScheduledMessage.id == message_id, ScheduledMessage.status == "pending")
            .with_for_update(skip_locked=True)
        )
        if message is None:
            return "skipped"
        application = await session.get(Application, message.application_id)
        applicant = await session.get(Applicant, application.applicant_id) if application else None
        if application is None or applicant is None or applicant.anonymized_at is not None:
            message.status = "cancelled"
            return "cancelled"
        if now > message.deadline:
            message.status = "dropped"
            return "dropped"
        branch_id = application.branch_prefs[0] if application.branch_prefs else None
        settings = await config.effective(session, branch_id)
        if message.kind in QUIET_KINDS and quiet_hours.in_quiet_hours(now, settings.quiet):
            moved = quiet_hours.schedule(
                now, deadline=message.deadline, now=now, quiet=settings.quiet
            )
            if moved is None or moved <= now:
                message.status = "dropped"
                return "dropped"
            message.due_at = moved
            return "deferred"
        try:
            sent = await _deliver(session, platform, message, application, applicant, settings)
        except Problem as exc:
            message.attempts += 1
            if message.attempts >= MAX_ATTEMPTS:
                message.status = "failed"
                await flag_call(session, application, _booking_ref(message), exc.slug)
                return "failed"
            message.due_at = now + timedelta(seconds=30 * 2**message.attempts)
            return "retry"
        if not sent:
            message.status = "undeliverable"
            await flag_call(session, application, _booking_ref(message), "no_channel")
            return "undeliverable"
        message.status = "sent"
        message.sent_at = now
        message.data = {**message.data, "sent": sent}
        return "sent"


def _booking_ref(message: ScheduledMessage) -> str | None:
    return message.ref_id if (message.ref_id or "").startswith("bkg_") else None


async def dispatch_due(
    sessionmaker: SessionMaker, platform: Platform, *, limit: int = 200
) -> dict[str, int]:
    """Send every due message (``fori-scheduler`` every 15 s); each in its own transaction."""
    async with system_session(sessionmaker) as session:
        due = (
            await session.execute(
                select(ScheduledMessage.id, ScheduledMessage.tenant_id)
                .where(
                    ScheduledMessage.status == "pending",
                    ScheduledMessage.due_at <= clock.now(),
                    installs.serving(ScheduledMessage.tenant_id),
                )
                .order_by(ScheduledMessage.due_at)
                .limit(limit)
            )
        ).all()
    outcomes: dict[str, int] = {}
    for message_id, tenant_id in due:
        outcome = await _process(sessionmaker, platform, message_id, tenant_id)
        outcomes[outcome] = outcomes.get(outcome, 0) + 1
    if due:
        log.info("messages_dispatched", **outcomes)
    return outcomes


# --- staff ---------------------------------------------------------------------------------------


async def branch_staff(
    session: AsyncSession, branch_id: str, *, leads: bool = False, region: bool = True
) -> list[str]:
    """Managers (and optionally shift leads) of a branch, plus its region managers."""
    branch = await session.get(Branch, branch_id)
    roles = ["manager", "shift_lead"] if leads else ["manager"]
    condition = and_(
        StaffAssignment.scope_kind == "branch",
        StaffAssignment.scope_id == branch_id,
        StaffAssignment.role.in_(roles),
    )
    if region and branch is not None and branch.region_id:
        condition = or_(
            condition,
            and_(
                StaffAssignment.scope_kind == "region",
                StaffAssignment.scope_id == branch.region_id,
            ),
        )
    users = await session.scalars(select(StaffAssignment.user_id).where(condition))
    return sorted(set(users.all()))


async def hq_users(platform: Platform, tenant_id: str) -> list[str]:
    members = await platform.org_members(tenant_id)
    return [m.user_id for m in members if m.role in {"owner", "admin", "recruiter"}]


async def notify_staff(
    platform: Platform,
    *,
    tenant_id: str,
    user_ids: Iterable[str],
    template: str,
    data: dict[str, Any],
    channels: tuple[str, ...] = ("in_app",),
    key: str | None = None,
) -> int:
    """In-app/push/email to staff; ids and short labels only. Best effort: logged on failure."""
    sent = 0
    for user_id in sorted(set(user_ids)):
        try:
            await platform.notify(
                Notification(
                    recipient=Recipient(user_id=user_id),
                    template=f"fori.{template}",
                    data=data,
                    channels=list(channels),
                    org_id=tenant_id,
                    idempotency_key=f"{key}:{user_id}" if key else None,
                )
            )
            sent += 1
        except Problem as exc:
            log.warning("staff_notification_failed", template=template, error=exc.slug)
    return sent
