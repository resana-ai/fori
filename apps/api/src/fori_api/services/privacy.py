"""Privacy by code (spec §5 "retention and deletion", §10): DSR export and erasure, account
erasure (``core.user.deleted``), consent revocation, the nightly retention sweep and anonymisation.

Erasure deletes every personal row of the applicant (applications, bookings, verdicts, decisions,
notes, documents and their files in Core, offers, threads, tokens, self-identification) and keeps
only anonymous funnel facts. Anonymisation (retention) keeps the structured, non-personal rows so
counts stay right, and removes name, phone, free text and files.
"""

import json
from collections.abc import Sequence
from datetime import timedelta
from typing import Any

import structlog
from sqlalchemy import delete, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from fori_api import clock
from fori_api.db import SessionMaker, system_session, tenant_session
from fori_api.events.aside import answer
from fori_api.models.agents import AgentAction, McpToolCall
from fori_api.models.candidates import (
    Applicant,
    Application,
    ApplySession,
    CandidateToken,
    EligibilityResult,
    OtpChallenge,
    OtpVerification,
    ReferralInvite,
    SelfId,
)
from fori_api.models.decisions import (
    Decision,
    DocumentRequest,
    Note,
    Offer,
    OfferBatch,
    ReviewRequest,
)
from fori_api.models.hiring import AbuseReport, Requisition
from fori_api.models.org import CapacityTemplate, StaffAssignment, UserPreference
from fori_api.models.platform import ErasedUser, IdempotencyRecord
from fori_api.models.scheduling import Booking, ScheduledMessage, Slot, WaitlistEntry
from fori_api.models.work import (
    ExportJob,
    InboxMessage,
    InboxThread,
    OfflineOp,
    RateCounter,
    SavedView,
    Task,
)
from fori_api.platform import Platform
from fori_api.platform.paths import segment
from fori_api.services import agent_actions, config, tombstones
from fori_api.services.common import cipher, global_phone_key

log = structlog.get_logger()


async def applications_of(session: AsyncSession, applicant: Applicant) -> list[Application]:
    return list(
        (
            await session.scalars(
                select(Application).where(Application.applicant_id == applicant.id)
            )
        ).all()
    )


async def export_applicant(session: AsyncSession, applicant: Applicant) -> dict[str, Any]:
    """Everything Fori holds about one person in one organisation (machine-readable)."""
    apps = await applications_of(session, applicant)
    ids = [a.id for a in apps]
    bookings = (await session.scalars(select(Booking).where(Booking.application_id.in_(ids)))).all()
    slots = {
        s.id: s
        for s in (
            await session.scalars(select(Slot).where(Slot.id.in_([b.slot_id for b in bookings])))
        ).all()
    }
    decisions = (
        await session.scalars(select(Decision).where(Decision.application_id.in_(ids)))
    ).all()
    docs = (
        await session.scalars(
            select(DocumentRequest).where(DocumentRequest.application_id.in_(ids))
        )
    ).all()
    offers = (await session.scalars(select(Offer).where(Offer.application_id.in_(ids)))).all()
    titles = {
        r.id: r.title
        for r in (
            await session.scalars(
                select(Requisition).where(Requisition.id.in_([a.requisition_id for a in apps]))
            )
        ).all()
    }
    return {
        "exported_at": clock.now().isoformat(),
        "applicant": {
            "name": applicant.name,
            "phone": cipher().decrypt(applicant.tenant_id, applicant.phone_enc)
            if applicant.phone_enc
            else None,
            "legal_age_band": applicant.legal_age_band,
            "pool_opt_in": applicant.pool_opt_in,
            "pool_until": applicant.pool_until.isoformat() if applicant.pool_until else None,
            "channels": [r.get("channel") for r in applicant.channel_refs],
        },
        "applications": [
            {
                "id": a.id,
                "title": titles.get(a.requisition_id, ""),
                "status": a.status,
                "applied_at": a.applied_at.isoformat(),
                "branch_prefs": a.branch_prefs,
                "shift_availability": a.shift_availability,
                "answers": a.answers,
                "verdicts": a.verdicts,
                "source": a.source_channel,
            }
            for a in apps
        ],
        "bookings": [
            {
                "id": b.id,
                "status": b.status,
                "starts_at": slots[b.slot_id].starts_at.isoformat() if b.slot_id in slots else None,
                "checked_in_at": b.checked_in_at.isoformat() if b.checked_in_at else None,
            }
            for b in bookings
        ],
        "decisions": [
            {"type": d.type, "reason_code": d.reason_code, "decided_at": d.decided_at.isoformat()}
            for d in decisions
            if d.undone_at is None
        ],
        "documents": [
            {"doc_type": i["doc_type"], "status": i["status"]} for d in docs for i in d.items
        ],
        "offers": [
            {
                "role": o.role_title,
                "status": o.status,
                "start_date": o.start_date.isoformat(),
                "pay": json.loads(cipher().decrypt(o.tenant_id, o.pay_enc)),
            }
            for o in offers
        ],
    }


async def _delete_files(platform: Platform, file_ids: list[str], org_id: str) -> None:
    for file_id in file_ids:
        try:
            await platform.delete_file(file_id, org_id=org_id)
        except Exception as exc:  # a missing file is already gone; never block an erasure
            log.warning("file_delete_failed", file_id=file_id, error=type(exc).__name__)


def _document_files(rows: list[DocumentRequest]) -> list[str]:
    return [f["file_id"] for r in rows for i in r.items for f in i["files"]]


async def erase_applicant(
    session: AsyncSession, platform: Platform, applicant: Applicant, *, reason: str
) -> int:
    """Delete one person's data in one organisation; aggregate funnel facts stay. Idempotent."""
    apps = await applications_of(session, applicant)
    ids = [a.id for a in apps]
    docs = list(
        (
            await session.scalars(
                select(DocumentRequest).where(DocumentRequest.application_id.in_(ids))
            )
        ).all()
    )
    voice = list(
        (
            await session.scalars(
                select(Note.voice_file_id).where(
                    Note.application_id.in_(ids), Note.voice_file_id.is_not(None)
                )
            )
        ).all()
    )
    await _delete_files(
        platform, _document_files(docs) + [v for v in voice if v], applicant.tenant_id
    )
    for app in apps:
        if app.grant_id:
            try:
                await platform.revoke_grant(app.grant_id)
            except Exception as exc:  # revoked or gone in Core already; never block an erasure
                log.warning("grant_revoke_failed", grant_id=app.grant_id, error=type(exc).__name__)
    offer_ids = list(
        (await session.scalars(select(Offer.id).where(Offer.application_id.in_(ids)))).all()
    )
    thread_ids = list(
        (
            await session.scalars(select(InboxThread.id).where(InboxThread.application_id.in_(ids)))
        ).all()
    )
    review_ids = list(
        (
            await session.scalars(
                select(ReviewRequest.id).where(ReviewRequest.application_id.in_(ids))
            )
        ).all()
    )
    doc_ids = [d.id for d in docs]
    refs = ids + offer_ids + review_ids + doc_ids
    if refs:
        await session.execute(delete(Task).where(Task.ref.in_(refs)))
    if ids:
        await session.execute(delete(InboxMessage).where(InboxMessage.thread_id.in_(thread_ids)))
        for model in (
            InboxThread,
            ScheduledMessage,
            CandidateToken,
            SelfId,
            ReviewRequest,
            Note,
            Decision,
            DocumentRequest,
            WaitlistEntry,
            EligibilityResult,
        ):
            await session.execute(delete(model).where(model.application_id.in_(ids)))
        slots = list(
            (
                await session.scalars(
                    select(Booking.slot_id).where(Booking.application_id.in_(ids))
                )
            ).all()
        )
        await session.execute(delete(Booking).where(Booking.application_id.in_(ids)))
        await session.execute(delete(Offer).where(Offer.application_id.in_(ids)))
        if offer_ids:
            for batch in (await session.scalars(select(OfferBatch))).all():
                if set(batch.offer_ids) & set(offer_ids):
                    batch.offer_ids = [o for o in batch.offer_ids if o not in offer_ids]
        await session.execute(
            update(ReferralInvite)
            .where(ReferralInvite.application_id.in_(ids))
            .values(phone_hash=None, application_id=None)
        )
        await session.execute(delete(Application).where(Application.id.in_(ids)))
        await _recount(session, slots)
    await session.execute(
        update(AbuseReport)
        .where(AbuseReport.reporter_phone_hash == applicant.phone_lookup)
        .values(reporter_phone_hash=None)
    )
    await session.execute(
        delete(ApplySession).where(ApplySession.phone_hash == applicant.phone_hash)
    )
    await session.execute(delete(Applicant).where(Applicant.id == applicant.id))
    log.info("applicant_erased", applicant_id=applicant.id, applications=len(ids), reason=reason)
    return len(ids)


async def _recount(session: AsyncSession, slot_ids: list[str]) -> None:
    from fori_api.services.scheduling import live_count

    for slot_id in set(slot_ids):
        slot = await session.get(Slot, slot_id)
        if slot is not None:
            slot.booked_count = await live_count(session, slot_id)


async def anonymize_applicant(
    session: AsyncSession, platform: Platform, applicant: Applicant
) -> None:
    """Retention end: no name, phone, free text or files; structured counts stay."""
    apps = await applications_of(session, applicant)
    ids = [a.id for a in apps]
    docs = list(
        (
            await session.scalars(
                select(DocumentRequest).where(DocumentRequest.application_id.in_(ids))
            )
        ).all()
    )
    await _delete_files(platform, _document_files(docs), applicant.tenant_id)
    for row in docs:
        row.items = [{**i, "files": [], "review_note": None, "suggestion": None} for i in row.items]
    threads = list(
        (
            await session.scalars(select(InboxThread.id).where(InboxThread.application_id.in_(ids)))
        ).all()
    )
    await session.execute(delete(InboxMessage).where(InboxMessage.thread_id.in_(threads or [""])))
    await session.execute(
        update(Note).where(Note.application_id.in_(ids or [""])).values(body="", voice_file_id=None)
    )
    await session.execute(
        delete(CandidateToken).where(CandidateToken.application_id.in_(ids or [""]))
    )
    await session.execute(
        delete(ScheduledMessage).where(ScheduledMessage.application_id.in_(ids or [""]))
    )
    for app in apps:
        app.answers = {k: v for k, v in app.answers.items() if not k.startswith("custom:")}
        app.referral_ref = None
        # the hashed key of the page or board record the person was imported from
        app.labels = [label for label in app.labels if not label.startswith("src:")]
    applicant.name = ""
    applicant.phone_enc = ""
    applicant.phone_hash = f"anon:{applicant.id}"
    applicant.phone_lookup = f"anon:{applicant.id}"
    applicant.channel_refs = []
    applicant.resana_user_id = None
    applicant.pool_opt_in = False
    applicant.anonymized_at = clock.now()


async def subjects(
    session: AsyncSession, *, user_id: str | None, phone: str | None
) -> list[Applicant]:
    """Applicants matching a DSR subject, across organisations (system session)."""
    conditions = []
    if user_id:
        conditions.append(Applicant.resana_user_id == user_id)
    if phone:
        from fori_common.phone import normalize_phone

        e164 = normalize_phone(phone)
        if e164:
            conditions.append(Applicant.phone_lookup == global_phone_key(e164))
    if not conditions:
        return []
    return list((await session.scalars(select(Applicant).where(or_(*conditions)))).all())


def subject_of(data: dict[str, Any]) -> tuple[str | None, list[str]]:
    """The person a DSR or consent event is about: Core's ``subject`` object (``user_id``,
    ``phones``), or ``user:<id>`` / ``phone:<e164>``."""
    subject = data.get("subject")
    user_id: str | None = data.get("user_id")
    phones: list[str] = [data["phone"]] if data.get("phone") else []
    if isinstance(subject, dict):
        user_id = subject.get("user_id") or user_id
        phones += [str(p) for p in subject.get("phones") or []]
        if subject.get("phone"):
            phones.append(str(subject["phone"]))
    elif isinstance(subject, str):
        kind, _, value = subject.partition(":")
        if kind == "user":
            user_id = value
        elif kind == "phone":
            phones.append(value)
    return user_id, list(dict.fromkeys(phones))


async def handle_dsr(session: AsyncSession, platform: Platform, data: dict[str, Any]) -> str:
    """``core.dsr.requested`` → export or erase in every organisation, then report to Core.

    A deletion with a ``user_id`` comes when Core erased the account (with ``core.user.deleted``):
    it erases everything Fori keeps about that account, whichever event arrives first, and both
    report the same counts. Core's answer holds counts, never personal data."""
    products = data.get("products", ["fori"])
    if (
        segment(data.get("dsr_id")) is None
        or not isinstance(products, list)
        or "fori" not in products
    ):
        return "ignored"
    user_id, phones = subject_of(data)
    kind = str(data.get("kind") or data.get("type") or "access")
    if kind in ("delete", "erase"):
        if user_id:
            counts = dict((await erase_user(session, platform, user_id, phones=phones)).counts)
        else:
            counts = {"applicants": 0, "applications": 0}
            for applicant in await _people(session, None, phones):
                counts["applications"] += await erase_applicant(
                    session, platform, applicant, reason="dsr"
                )
                counts["applicants"] += 1
        await answer(
            session,
            platform,
            dsr_id=data["dsr_id"],
            status="completed",
            summary={"counts": counts},
        )
        return "erased"
    export = {"product": "fori", "organisations": []}
    for applicant in await _people(session, user_id, phones):
        export["organisations"].append(  # type: ignore[attr-defined]
            {"org_id": applicant.tenant_id, **await export_applicant(session, applicant)}
        )
    file_id = await platform.store_file(
        filename=f"fori-dsr-{data['dsr_id']}.json",
        content_type="application/json",
        data=json.dumps(export, ensure_ascii=False, indent=2).encode(),
        purpose="dsr_export",
        org_id=None,
    )
    await answer(
        session, platform, dsr_id=data["dsr_id"], status="completed", export_file_id=file_id
    )
    return "exported"


async def _people(session: AsyncSession, user_id: str | None, phones: list[str]) -> list[Applicant]:
    found = {a.id: a for a in await subjects(session, user_id=user_id, phone=None)}
    for phone in phones:
        found.update({a.id: a for a in await subjects(session, user_id=None, phone=phone)})
    return list(found.values())


# --- account erasure (core.user.deleted) --------------------------------------------------------


async def erase_user(
    session: AsyncSession,
    platform: Platform,
    user_id: str,
    *,
    phones: Sequence[str] = (),
    requested_at: Any = None,
    erased_at: Any = None,
) -> ErasedUser:
    """Core erased a Resana account: everything Fori keeps about that ``user_id`` goes, in every
    organisation (Core allows 30 days; Fori does it when the event arrives). System session.

    - As an applicant: every applicant linked to the account, or matching the ``phones`` of the
      DSR's subject, is erased as a DSR erasure is; unfinished applies from Resana's board go.
    - As a manager: staff assignments, preferences, private saved views, offline operations and
      agent tool-call records are deleted; open tasks and inbox threads go back to the shared
      queue; the person stops hosting slots; agent actions they asked for that nobody decided
      lapse.
    - What the person did for an organisation (decisions, notes, offers sent) keeps the user id:
      Core keeps that id as a tombstone that resolves to nobody.

    The tombstone is written first, in the same transaction, and keeps the counts; running it
    again finds nothing more."""
    tombstone = await tombstones.record_erasure(
        session, user_id, requested_at=requested_at, erased_at=erased_at
    )
    counts: dict[str, int] = {"applicants": 0, "applications": 0}
    for applicant in await _people(session, user_id, list(phones)):
        counts["applications"] += await erase_applicant(
            session, platform, applicant, reason="account_erased"
        )
        counts["applicants"] += 1
    for name, statement in (
        (
            "apply_sessions",
            delete(ApplySession).where(
                ApplySession.answers_partial["resana_user_id"].astext == user_id
            ),
        ),
        ("staff_assignments", delete(StaffAssignment).where(StaffAssignment.user_id == user_id)),
        ("preferences", delete(UserPreference).where(UserPreference.user_id == user_id)),
        (
            "saved_views",
            delete(SavedView).where(SavedView.owner_id == user_id, SavedView.scope == "private"),
        ),
        ("offline_ops", delete(OfflineOp).where(OfflineOp.user_id == user_id)),
        ("agent_calls", delete(McpToolCall).where(McpToolCall.subject == user_id)),
        (
            "tasks_unassigned",
            update(Task)
            .where(Task.assignee_id == user_id, Task.status.in_(("open", "snoozed")))
            .values(assignee_id=None),
        ),
        (
            "threads_unassigned",
            update(InboxThread).where(InboxThread.assignee_id == user_id).values(assignee_id=None),
        ),
    ):
        result = await session.execute(statement)
        counts[name] = int(getattr(result, "rowcount", 0) or 0)
    hosting: list[Slot | CapacityTemplate] = [
        *(await session.scalars(select(Slot).where(Slot.host_user_ids.contains([user_id])))).all(),
        *(
            await session.scalars(
                select(CapacityTemplate).where(CapacityTemplate.host_user_ids.contains([user_id]))
            )
        ).all(),
    ]
    for row in hosting:
        row.host_user_ids = [u for u in row.host_user_ids if u != user_id]
    counts["hosting"] = len(hosting)
    pending = (
        await session.scalars(
            select(AgentAction).where(
                AgentAction.requested_by == user_id, AgentAction.status == "pending"
            )
        )
    ).all()
    for action in pending:
        action.error = {"code": "requester_erased"}
        await agent_actions.lapse(session, action)
    counts["agent_actions_lapsed"] = len(pending)
    tombstones.add_counts(tombstone, counts)
    log.info("user_erased", **{k: v for k, v in counts.items() if v})
    return tombstone


# --- nightly retention (04:00) ------------------------------------------------------------------


async def retention_sweep(sessionmaker: SessionMaker, platform: Platform) -> dict[str, int]:
    """Apply each organisation's ``retention`` settings (spec §5 table); idempotent."""
    async with system_session(sessionmaker) as session:
        tenants = sorted(set((await session.scalars(select(Applicant.tenant_id).distinct())).all()))
    totals = {"anonymized": 0, "documents": 0, "voice": 0, "pool": 0, "self_ids": 0}
    for tenant_id in tenants:
        async with tenant_session(sessionmaker, tenant_id) as session:
            counts = await _retain_tenant(session, platform, tenant_id)
        for key, value in counts.items():
            totals[key] = totals.get(key, 0) + value
    async with system_session(sessionmaker) as session:
        totals["housekeeping"] = await _housekeeping(session, platform)
    return totals


async def _retain_tenant(
    session: AsyncSession, platform: Platform, tenant_id: str
) -> dict[str, int]:
    retention, _ = await config.read(session, "retention")
    settings = config.RetentionSettings.model_validate(retention.model_dump())
    now = clock.now()
    today = now.date()
    counts = {"anonymized": 0, "documents": 0, "voice": 0, "pool": 0, "self_ids": 0}
    rows = (
        await session.execute(
            select(Applicant, Application, Requisition)
            .join(Application, Application.applicant_id == Applicant.id)
            .join(Requisition, Requisition.id == Application.requisition_id)
            .where(Applicant.anonymized_at.is_(None))
        )
    ).all()
    by_person: dict[str, list[tuple[Application, Requisition]]] = {}
    people: dict[str, Applicant] = {}
    for applicant, application, requisition in rows:
        people[applicant.id] = applicant
        by_person.setdefault(applicant.id, []).append((application, requisition))
    for applicant_id, items in by_person.items():
        hired = [a for a, _ in items if a.status == "hired"]
        if hired:
            started = await session.scalar(
                select(Offer.start_date).where(
                    Offer.application_id.in_([a.id for a in hired]), Offer.status == "accepted"
                )
            )
            if started and started + timedelta(days=365) < today:
                await anonymize_applicant(session, platform, people[applicant_id])
                counts["anonymized"] += 1
            continue
        ends = [
            r.closed_at.date() + timedelta(days=settings.not_hired_days)
            for a, r in items
            if r.closed_at is not None
        ]
        open_requisition = any(r.closed_at is None for _, r in items)
        if not open_requisition and ends and max(ends) < today:
            await anonymize_applicant(session, platform, people[applicant_id])
            counts["anonymized"] += 1
    # documents of people not hired: documents_days after the final decision
    for row in (
        await session.execute(
            select(DocumentRequest, Application)
            .join(Application, Application.id == DocumentRequest.application_id)
            .where(Application.status.in_(("rejected", "withdrawn")))
        )
    ).all():
        request, application = row
        if application.status_changed_at + timedelta(days=settings.documents_days) < now:
            files = _document_files([request])
            if files:
                await _delete_files(platform, files, tenant_id)
                request.items = [{**i, "files": []} for i in request.items]
                counts["documents"] += len(files)
    # hired: documents leave Fori at most 90 days after acceptance (handover to HR or Pazira)
    for request, offer in (
        await session.execute(
            select(DocumentRequest, Offer)
            .join(Offer, Offer.application_id == DocumentRequest.application_id)
            .where(Offer.status == "accepted")
        )
    ).all():
        if offer.accepted_at and offer.accepted_at + timedelta(days=90) < now:
            files = _document_files([request])
            if files:
                await _delete_files(platform, files, tenant_id)
                request.items = [{**i, "files": []} for i in request.items]
                counts["documents"] += len(files)
    for note in (
        await session.scalars(
            select(Note).where(
                Note.voice_file_id.is_not(None),
                Note.created_at < now - timedelta(days=settings.voice_days),
            )
        )
    ).all():
        await _delete_files(platform, [note.voice_file_id or ""], tenant_id)
        note.voice_file_id = None
        counts["voice"] += 1
    pool = await session.execute(
        update(Applicant)
        .where(Applicant.pool_opt_in.is_(True), Applicant.pool_until < today)
        .values(pool_opt_in=False)
    )
    counts["pool"] = int(getattr(pool, "rowcount", 0) or 0)
    gone = await session.execute(delete(SelfId).where(SelfId.retention_until < today))
    counts["self_ids"] = int(getattr(gone, "rowcount", 0) or 0)
    await session.execute(delete(ApplySession).where(ApplySession.expires_at < now))
    await session.execute(
        update(ReferralInvite)
        .where(ReferralInvite.status == "sent", ReferralInvite.expires_at < now)
        .values(status="expired")
    )
    await session.execute(
        delete(ReferralInvite).where(
            ReferralInvite.status == "expired", ReferralInvite.expires_at < now - timedelta(days=30)
        )
    )
    await session.execute(
        update(AbuseReport)
        .where(AbuseReport.created_at < now - timedelta(days=365))
        .values(reporter_phone_hash=None)
    )
    for job in (
        await session.scalars(
            select(ExportJob).where(ExportJob.expires_at < now, ExportJob.file_id.is_not(None))
        )
    ).all():
        await _delete_files(platform, [job.file_id or ""], tenant_id)
        job.file_id = None
        job.status = "expired"
    return counts


async def _housekeeping(session: AsyncSession, platform: Platform) -> int:
    now = clock.now()
    removed = 0
    for model, column, age in (
        (OtpChallenge, OtpChallenge.created_at, timedelta(days=1)),
        (OtpVerification, OtpVerification.created_at, timedelta(days=1)),
        (RateCounter, RateCounter.window_start, timedelta(days=2)),
        (CandidateToken, CandidateToken.expires_at, timedelta(days=30)),
        (IdempotencyRecord, IdempotencyRecord.expires_at, timedelta(0)),
        (McpToolCall, McpToolCall.created_at, timedelta(days=1)),
    ):
        result = await session.execute(delete(model).where(column < now - age))
        removed += int(getattr(result, "rowcount", 0) or 0)
    result = await session.execute(
        delete(ScheduledMessage).where(
            ScheduledMessage.status.notin_(("pending", "suspended")),
            ScheduledMessage.due_at < now - timedelta(days=30),
        )
    )
    removed += int(getattr(result, "rowcount", 0) or 0)
    # nobody decided in time: the agent's request lapses (its run is told by the event)
    for action in (
        await session.scalars(
            select(AgentAction).where(AgentAction.status == "pending", AgentAction.expires_at < now)
        )
    ).all():
        await agent_actions.lapse(session, action)
        removed += 1
    return removed


async def revoke_consent(session: AsyncSession, platform: Platform, data: dict[str, Any]) -> int:
    """``core.consent.revoked``: leave the pool, drop grants (and the self-identification).

    Core names the revoked ``grant_id`` (and its purpose); a person-wide revocation names the
    ``user_id`` or ``phone`` instead."""
    grant_id = data.get("grant_id")
    if grant_id and not (data.get("user_id") or data.get("phone")):
        granted = (
            await session.scalars(select(Application).where(Application.grant_id == grant_id))
        ).all()
        for application in granted:
            application.grant_id = None
        return len(granted)
    people = await subjects(session, user_id=data.get("user_id"), phone=data.get("phone"))
    purpose = data.get("purpose", "")
    for applicant in people:
        if purpose in ("", "fori_pool"):
            applicant.pool_opt_in = False
            applicant.pool_until = None
        apps = await applications_of(session, applicant)
        if purpose in ("", "fori_self_id"):
            await session.execute(
                delete(SelfId).where(SelfId.application_id.in_([a.id for a in apps] or [""]))
            )
        for app in apps:
            if app.grant_id and (not data.get("grant_id") or data["grant_id"] == app.grant_id):
                app.grant_id = None
    return len(people)
