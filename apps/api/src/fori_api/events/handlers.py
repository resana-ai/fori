"""Reactions to Core and partner events (spec §9 "consumed events").

Every handler runs in a system session after its CloudEvent id was recorded, so a redelivered
event changes nothing twice; handlers bind the organisation of the rows they touch.
"""

from datetime import datetime, timedelta
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from fori_api import clock
from fori_api.domain.text import render
from fori_api.errors import Problem
from fori_api.events.consumer import Handler
from fori_api.ids import new_id
from fori_api.models.candidates import Applicant, Application, ApplySession
from fori_api.models.hiring import Opening, Publication, Requisition
from fori_api.models.org import StaffAssignment
from fori_api.models.scheduling import Booking, ScheduledMessage
from fori_api.models.work import InboxThread, Task
from fori_api.platform import Platform
from fori_api.services import (
    closure,
    config,
    distribution,
    documents,
    installs,
    messaging,
    portal,
    privacy,
    tombstones,
)
from fori_api.services.common import bind_tenant
from fori_api.settings import Settings, get_settings

log = structlog.get_logger()

TOPICS = [
    "core.dsr",
    "core.consent",
    "core.user",
    "core.member",
    "core.org",
    "core.product",
    "core.message",
    "core.contact",
    "core.file",
    "core.document",
    "core.job",
    "core.application",
    "core.entitlement",
    "core.integration",
    "core.connection",
    "core.ai",
    "pazira.onboarding",
]
# topics of the old Core only (FORI_LEGACY_CORE_INTEGRATIONS)
LEGACY_TOPICS = ["core.companion"]


def topics(settings: Settings) -> list[str]:
    selected = TOPICS.copy()
    if settings.legacy_core_integrations:
        selected.extend(LEGACY_TOPICS)
    if settings.voice_available:
        selected.append("core.realtime")
    return selected


async def on_dsr_requested(
    session: AsyncSession, platform: Platform, event: dict[str, Any]
) -> None:
    """Export or erase the person's data in every organisation, then report to Core."""
    outcome = await privacy.handle_dsr(session, platform, event["data"])
    if outcome != "ignored":
        log.info("dsr_handled", dsr_id=event["data"]["dsr_id"], outcome=outcome)


async def on_consent_revoked(
    session: AsyncSession, platform: Platform, event: dict[str, Any]
) -> None:
    await privacy.revoke_consent(session, platform, event["data"])


async def on_user_deleted(session: AsyncSession, platform: Platform, event: dict[str, Any]) -> None:
    """Core erased the account: everything Fori keeps about it goes, in every organisation, and a
    tombstone keeps replays from bringing it back (``privacy.erase_user``)."""
    data = event["data"]
    user_id = data.get("user_id")
    if not user_id:
        return
    await privacy.erase_user(
        session,
        platform,
        str(user_id),
        requested_at=data.get("requested_at"),
        erased_at=data.get("erased_at"),
    )


async def on_member_removed(
    session: AsyncSession, platform: Platform, event: dict[str, Any]
) -> None:
    """A manager left: access ends now; their tasks and threads go back to the shared queue.
    For an erased account (``reason: erased``) Core already deleted its relations, and
    ``core.user.deleted`` erases the rest."""
    data = event["data"]
    org_id, user_id = data.get("org_id"), data.get("user_id")
    if not org_id or not user_id:
        return
    erased = data.get("reason") == "erased"
    await bind_tenant(session, org_id)
    for row in (
        await session.scalars(select(StaffAssignment).where(StaffAssignment.user_id == user_id))
    ).all():
        if not erased:
            await platform.authz_delete(
                subject=f"user:{user_id}",
                relation=row.role,
                object=f"{row.scope_kind}:{row.scope_id}",
                org_id=row.tenant_id,
            )
        await session.delete(row)
    for task in (
        await session.scalars(
            select(Task).where(Task.assignee_id == user_id, Task.status.in_(("open", "snoozed")))
        )
    ).all():
        task.assignee_id = None
    for thread in (
        await session.scalars(select(InboxThread).where(InboxThread.assignee_id == user_id))
    ).all():
        thread.assignee_id = None
    log.info("member_removed", org_id=org_id, erased=erased)


async def on_org_closed(session: AsyncSession, platform: Platform, event: dict[str, Any]) -> None:
    """The owner closed the organisation in Core: Fori stops serving it (``closure.close_org``)."""
    data = event["data"]
    if data.get("org_id"):
        await closure.close_org(
            session, platform, str(data["org_id"]), closed_at=data.get("closed_at")
        )


def _event_time(event: dict[str, Any]) -> datetime:
    value = event.get("time")
    if isinstance(value, datetime):
        return value
    if isinstance(value, str) and value:
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            pass
    return clock.now()


async def on_product_installed(
    session: AsyncSession, platform: Platform, event: dict[str, Any]
) -> None:
    """Fori was installed (again) for the organisation in Core: what was paused resumes
    (``installs``)."""
    data = event["data"]
    if data.get("product") == "fori" and data.get("org_id"):
        await installs.record(
            session,
            str(data["org_id"]),
            installed=True,
            at=_event_time(event),
            source=str(data.get("source") or "") or None,
        )


async def on_product_uninstalled(
    session: AsyncSession, platform: Platform, event: dict[str, Any]
) -> None:
    """An owner or admin uninstalled Fori in Core: Core refuses Fori's service token for the
    organisation from now on, so Fori pauses its channels and queued texts and its loops skip it
    until it is installed again (``installs``)."""
    data = event["data"]
    if data.get("product") == "fori" and data.get("org_id"):
        await installs.record(session, str(data["org_id"]), installed=False, at=_event_time(event))


async def _message(session: AsyncSession, provider_id: str) -> ScheduledMessage | None:
    rows = (
        await session.scalars(
            select(ScheduledMessage).where(
                ScheduledMessage.status == "sent",
                ScheduledMessage.data["sent"].contains({"sms": provider_id}),
            )
        )
    ).all()
    return rows[0] if rows else None


async def on_message_failed(
    session: AsyncSession, platform: Platform, event: dict[str, Any]
) -> None:
    """SMS failed: the bot if the applicant started it, otherwise «call the applicant»."""
    data = event["data"]
    message = await _message(session, str(data.get("notification_id") or data.get("message_id")))
    if message is None:
        return
    await bind_tenant(session, message.tenant_id)
    application = await session.get(Application, message.application_id)
    applicant = await session.get(Applicant, application.applicant_id) if application else None
    if application is None or applicant is None:
        return
    bots = messaging.bot_channels(applicant)
    if bots:
        settings = await config.effective(session)
        variables = {
            **message.data.get("variables", {}),
            "sender": await messaging.sender_name(session, platform, message.tenant_id),
        }
        text = render(message.kind, variables, settings.templates.get(message.kind))
        for ref in bots:
            await platform.send_message(
                channel=ref["channel"],
                chat_id=ref["chat_id"],
                text=text,
                buttons=message.data.get("buttons") or None,
                org_id=message.tenant_id,
            )
        message.data = {**message.data, "fallback": "bot"}
        return
    booking_id = message.ref_id if (message.ref_id or "").startswith("bkg_") else None
    await messaging.flag_call(session, application, booking_id, "sms_failed")
    message.data = {**message.data, "fallback": "call"}


async def on_message_delivered(
    session: AsyncSession, platform: Platform, event: dict[str, Any]
) -> None:
    data = event["data"]
    message = await _message(session, str(data.get("message_id") or data.get("notification_id")))
    if message is not None:
        message.data = {**message.data, "delivered_at": event.get("time")}


async def on_message_received(
    session: AsyncSession, platform: Platform, event: dict[str, Any]
) -> None:
    """An applicant answered one of Fori's messages (an SMS reply, a messenger answer): the
    words continue their inbox thread. The event carries references only; Fori reads the text
    from Core with ``GET /messages/{message_id}``."""
    data = event["data"]
    if data.get("product") not in (None, "fori") or not data.get("in_reply_to"):
        return
    sent = await _message(session, str(data["in_reply_to"]))
    application = await session.get(Application, sent.application_id) if sent else None
    if application is None:
        return
    await bind_tenant(session, application.tenant_id)
    reply = await platform.message(message_id=str(data["message_id"]), org_id=application.tenant_id)
    text = str(reply.get("text") or "").strip()
    if text:
        channel = str(reply.get("channel") or data.get("channel") or "sms")
        await portal.message(session, platform, application, text[:1000], channel, False)


async def on_contact_unsubscribed(
    session: AsyncSession, platform: Platform, event: dict[str, Any]
) -> None:
    """Stop that channel; bookings nobody can reach any more get «call the applicant»."""
    data = event["data"]
    channel = data.get("channel", "sms")
    people = await privacy.subjects(session, user_id=data.get("user_id"), phone=data.get("phone"))
    # the STOP answered one of Fori's messages: Core names it and the reference Fori sent it
    # with (the application); contact hashes are Core's own and cannot be matched here
    sent = await _message(session, str(data["message_id"])) if data.get("message_id") else None
    application_id = sent.application_id if sent is not None else data.get("ref")
    application = await session.get(Application, str(application_id)) if application_id else None
    applicant = await session.get(Applicant, application.applicant_id) if application else None
    if applicant is not None:
        people.append(applicant)
    if data.get("chat_id"):
        people += list(
            (
                await session.scalars(
                    select(Applicant).where(
                        Applicant.channel_refs.contains(
                            [{"channel": channel, "chat_id": str(data["chat_id"])}]
                        )
                    )
                )
            ).all()
        )
    for applicant in {p.id: p for p in people}.values():
        await bind_tenant(session, applicant.tenant_id)
        if channel not in applicant.stopped_channels:
            applicant.stopped_channels = [*applicant.stopped_channels, channel]
        reachable = channel != "sms" or bool(messaging.bot_channels(applicant))
        if reachable:
            continue
        for booking in (
            await session.scalars(
                select(Booking)
                .join(Application, Application.id == Booking.application_id)
                .where(
                    Application.applicant_id == applicant.id,
                    Booking.status.in_(("booked", "confirmed")),
                )
            )
        ).all():
            booking.call_flag = True


async def on_file_scanned(session: AsyncSession, platform: Platform, event: dict[str, Any]) -> None:
    """Core's scan verdict: ``scan_status`` is clean, infected, not_scanned (no scanner) or
    queued (the scanner was down; another event follows)."""
    data = event["data"]
    status = str(data.get("scan_status") or "queued")
    if status == "not_scanned" and get_settings().accept_unscanned_files:
        status = "clean"
    if status in ("queued", "not_scanned"):
        return
    await documents.scanned(session, platform, file_id=str(data["file_id"]), result=status)


async def on_document_done(
    session: AsyncSession, platform: Platform, event: dict[str, Any]
) -> None:
    """Posters, PDFs and legibility checks are requested synchronously; nothing to do here."""
    log.info("document_event", type=event["type"])


async def on_job_published(
    session: AsyncSession, platform: Platform, event: dict[str, Any]
) -> None:
    """Core ``jobs`` confirmed the Resana mirror of an opening: the channel is live."""
    data = event["data"]
    if data.get("product") != "fori":
        return
    opening_id = data.get("external_id")  # the opening id Fori gave Core (POST /jobs)
    opening = await session.get(Opening, opening_id) if opening_id else None
    if opening is None:
        return
    await bind_tenant(session, opening.tenant_id)
    opening.resana_job_id = data.get("job_id")
    publication = await session.scalar(
        select(Publication).where(
            Publication.opening_id == opening.id, Publication.channel == "resana"
        )
    )
    if publication is not None and publication.status in ("published", "pending"):
        publication.status = "live"
        publication.external_ref = data.get("job_id")
        publication.external_url = data.get("url") or publication.external_url


async def on_job_closed(session: AsyncSession, platform: Platform, event: dict[str, Any]) -> None:
    """Core closed the Resana mirror of an opening. ``reason: org_closed``: the organisation was
    closed and Core withdrew its jobs itself, so the channel is closed without calling Core again
    (``core.org.closed`` closes the rest). ``reason: product`` is Fori's own close coming back."""
    data = event["data"]
    if data.get("product") != "fori" or data.get("reason") != "org_closed":
        return
    opening = await session.get(Opening, str(data.get("external_id") or ""))
    if opening is None:
        return
    await bind_tenant(session, opening.tenant_id)
    publication = await session.scalar(
        select(Publication).where(
            Publication.opening_id == opening.id, Publication.channel == "resana"
        )
    )
    if publication is None or publication.status in ("closed", "removed"):
        return
    publication.status = "closed"
    publication.removed_at = clock.now()
    publication.version += 1
    log.info("resana_job_closed", opening_id=opening.id, reason="org_closed")


async def on_application_created(
    session: AsyncSession, platform: Platform, event: dict[str, Any]
) -> None:
    """Applied with a Resana profile: an apply session and a link to answer the branch,
    shift and legal-age questions (the application is created when they finish)."""
    data = event["data"]
    if data.get("product") != "fori":
        return
    opening = await session.get(Opening, str(data.get("external_job_id") or ""))
    if opening is None:
        return
    await bind_tenant(session, opening.tenant_id)
    existing = await session.scalar(
        select(ApplySession).where(
            ApplySession.opening_id == opening.id,
            ApplySession.answers_partial["resana_application_id"].astext
            == str(data.get("application_id")),
        )
    )
    if existing is not None:
        return
    if await tombstones.closed(session, opening.tenant_id):
        return
    # the event names the application only; who applied is read with the grant they gave
    try:
        applied = await platform.job_application(
            str(data.get("application_id")),
            org_id=opening.tenant_id,
            grant_id=data.get("grant_id"),
        )
    except Problem as exc:
        if exc.status in (404, 409, 410):  # withdrawn, erased with its account, or org closed
            log.info("board_application_gone", status=exc.status)
            return
        raise
    if await tombstones.erased(session, str(applied.get("user_id") or "")):
        return  # a replay after the account was erased: nothing of the person comes back
    row = ApplySession(
        id=new_id("aps"),
        tenant_id=opening.tenant_id,
        opening_id=opening.id,
        requisition_id=opening.requisition_id,
        channel="web",
        step="resana_profile",
        answers_partial={
            "resana_application_id": data.get("application_id"),
            "resana_user_id": applied.get("user_id"),
            "grant_id": data.get("grant_id"),
        },
        expires_at=clock.now() + timedelta(days=7),
    )
    session.add(row)
    from fori_api.platform.models import Notification, Recipient
    from fori_api.services.scheduling import apply_url

    requisition = await session.get(Requisition, opening.requisition_id)
    # Fori writes the words, as for every applicant text: Core declares no copy for this template
    text = render(
        "continue_apply",
        {
            "sender": await messaging.sender_name(session, platform, opening.tenant_id),
            "title": requisition.title if requisition else opening.slug,
            "apply_url": apply_url(f"/apply/{opening.slug}?session={row.id}"),
        },
    )
    await platform.notify(
        Notification(
            recipient=Recipient(user_id=str(applied.get("user_id"))),
            template="fori.complete_profile_apply",
            data={"text": text},
            channels=["in_app", "sms"],
            org_id=opening.tenant_id,
            idempotency_key=f"{data.get('application_id')}:complete",
        )
    )
    await messaging.record_sms(session, opening.tenant_id)


async def on_application_withdrawn(
    session: AsyncSession, platform: Platform, event: dict[str, Any]
) -> None:
    """The person withdrew in Resana; Fori's own status echoes are ignored."""
    data = event["data"]
    if event["type"].endswith("status_changed") and data.get("status") != "withdrawn":
        return
    if data.get("actor") == "fori":
        return
    application = await session.scalar(
        select(Application).where(Application.resana_application_id == data.get("application_id"))
    )
    if application is None:
        return
    await bind_tenant(session, application.tenant_id)
    await portal.withdraw(session, platform, application, "resana")


async def on_connection_failed(
    session: AsyncSession, platform: Platform, event: dict[str, Any]
) -> None:
    """The company's messenger bot lost its token or its rights (Core marked the connection
    ``error``): the ads posted through it are marked failed with Core's reason, and HQ is told
    once per connection so a person reconnects the bot in Resana's integrations."""
    data = event["data"]
    publications = (
        await session.scalars(
            select(Publication).where(Publication.connection_id == data.get("connection_id"))
        )
    ).all()
    tenants: set[str] = set()
    for publication in publications:
        await bind_tenant(session, publication.tenant_id)
        publication.status = "failed"
        publication.error = f"connection {data.get('reason') or 'failed'}"[:200]
        tenants.add(publication.tenant_id)
    for tenant_id in tenants:
        await messaging.notify_staff(
            platform,
            tenant_id=tenant_id,
            user_ids=await messaging.hq_users(platform, tenant_id),
            template="publication_failed",
            data={
                "connection_id": str(data.get("connection_id")),
                "provider": str(data.get("provider") or ""),
                "reason": str(data.get("reason") or ""),
            },
            channels=("email", "in_app"),
            key=f"{data.get('connection_id')}:failed:{event.get('id')}",
        )


async def on_connection_revoked(
    session: AsyncSession, platform: Platform, event: dict[str, Any]
) -> None:
    connection_id = event["data"].get("connection_id")
    for publication in (
        await session.scalars(select(Publication).where(Publication.connection_id == connection_id))
    ).all():
        await bind_tenant(session, publication.tenant_id)
        publication.status = "unavailable"
        publication.error = "connection revoked"


async def on_quiet(session: AsyncSession, platform: Platform, event: dict[str, Any]) -> None:
    """Plan cache and AI budget: Fori reads entitlements live and every AI use has a fallback."""
    log.info("noted", type=event["type"])


async def on_voice_screening_completed(
    session: AsyncSession, platform: Platform, event: dict[str, Any]
) -> None:
    """Resana's realtime layer finished a voice screening Fori asked for (README "AI and
    agents"): the answers only fill what the applicant left open and the rules decide again."""
    from fori_api.services import voice

    if not get_settings().voice_available:
        return
    await voice.on_completed(session, event["data"])


async def on_onboarding_completed(
    session: AsyncSession, platform: Platform, event: dict[str, Any]
) -> None:
    """Pazira finished onboarding: a label on the hire in the branch and HQ views.

    ``source_ref`` is the ``hire_ref`` of ``fori.candidate.hired`` (``{product, ref_id}``, the
    ref being the Fori application); another product's hire is not Fori's to label."""
    ref = event["data"].get("source_ref")
    if not isinstance(ref, dict) or ref.get("product") != "fori" or not ref.get("ref_id"):
        return
    application = await session.get(Application, str(ref["ref_id"]))
    if application is None or application.tenant_id != event["data"].get("tenant_id"):
        return
    await bind_tenant(session, application.tenant_id)
    if "onboarding_completed" not in application.labels:
        application.labels = [*application.labels, "onboarding_completed"]


async def on_companion_task(
    session: AsyncSession, platform: Platform, event: dict[str, Any]
) -> None:
    """The browser paired with the company finished (or gave up on) work for a board ad: the
    post is live with its links, closed, or its applicants are in the review queue. Old Core only:
    Core v2 never announces it."""
    data = event["data"]
    if not distribution.legacy_core():
        return
    tenant_id = event.get("tenantid") or data.get("org_id")
    if data.get("product") != "fori" or not data.get("ref") or not tenant_id:
        return
    await bind_tenant(session, str(tenant_id))
    publication = await session.get(Publication, str(data["ref"]))
    if publication is None or publication.mode != distribution.COMPANION:
        return
    task = await platform.companion_get(org_id=str(tenant_id), task_id=str(data["task_id"]))
    if task is not None:
        await distribution.companion_result(session, platform, publication, task)


HANDLERS: dict[str, Handler] = {
    "core.dsr.requested": on_dsr_requested,
    "core.consent.revoked": on_consent_revoked,
    "core.user.deleted": on_user_deleted,
    "core.member.removed": on_member_removed,
    "core.org.closed": on_org_closed,
    "core.product.installed": on_product_installed,
    "core.product.uninstalled": on_product_uninstalled,
    "core.message.failed": on_message_failed,
    "core.message.delivered": on_message_delivered,
    "core.message.received": on_message_received,
    "core.contact.unsubscribed": on_contact_unsubscribed,
    "core.file.scanned": on_file_scanned,
    "core.document.parsed": on_document_done,
    "core.document.rendered": on_document_done,
    "core.job.published": on_job_published,
    "core.job.closed": on_job_closed,
    "core.application.created": on_application_created,
    "core.application.status_changed": on_application_withdrawn,
    "core.application.withdrawn": on_application_withdrawn,
    "core.entitlement.changed": on_quiet,
    "core.connection.failed": on_connection_failed,
    "core.connection.revoked": on_connection_revoked,
    "core.ai.budget_exceeded": on_quiet,
    "pazira.onboarding.completed": on_onboarding_completed,
    "core.companion.task_done": on_companion_task,
    "core.companion.task_failed": on_companion_task,
    "core.realtime.screening.completed": on_voice_screening_completed,
}
