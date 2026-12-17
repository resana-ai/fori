"""Applications for staff: lists in the declared order, walk-ins, send-link, decisions (people
only), undo, bulk actions, notes, document requests, calls, transfers, outcomes and reviews."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import or_, select, true
from sqlalchemy.dialects.postgresql import array
from sqlalchemy.ext.asyncio import AsyncSession

from fori_api import clock
from fori_api.access import Access, access
from fori_api.deps import PlatformDep, TenantDB
from fori_api.domain.display import slot_display
from fori_api.errors import Problem, problem_responses
from fori_api.idempotency import IdempotentRoute
from fori_api.ids import new_id
from fori_api.models.candidates import Applicant, Application, EligibilityResult
from fori_api.models.decisions import Decision, DocumentRequest, Note, Offer, ReviewRequest
from fori_api.models.hiring import Opening, Requisition
from fori_api.models.org import Branch
from fori_api.models.scheduling import Booking, ScheduledMessage, Slot
from fori_api.models.work import Task
from fori_api.pagination import Cursor, Limit, Page, paginate, paginate_ascending, total_of
from fori_api.platform.models import Notification, Recipient
from fori_api.problems import human_required
from fori_api.ratelimit import check
from fori_api.schemas.work import (
    ApplicationItem,
    BulkIn,
    BulkOut,
    DecisionIn,
    DecisionOut,
    DocumentRequestIn,
    KadrJob,
    KadrJobPage,
    KadrTransferIn,
    NoteIn,
    NoteOut,
    OutcomeConfirmIn,
    ReviewResolveIn,
    SendLinkIn,
    TransferIn,
    UploadIn,
    WalkInIn,
)
from fori_api.services import (
    apply,
    config,
    decisions,
    documents,
    kadr,
    messaging,
    scheduling,
    tokens,
)
from fori_api.services.common import cipher, get, phone_keys
from fori_api.services.events import audit
from fori_api.services.lifecycle import set_status
from fori_api.services.search import matches
from fori_common.phone import mask_phone

router = APIRouter(tags=["applications"], route_class=IdempotentRoute)

Lead = Annotated[Access, Depends(access("fori.applications:read", "shift_lead"))]
LeadWrite = Annotated[Access, Depends(access("fori.applications:write", "shift_lead"))]
Manager = Annotated[Access, Depends(access("fori.applications:write", "branch_manager"))]
ManagerRead = Annotated[Access, Depends(access("fori.applications:read", "branch_manager"))]
HumanManager = Annotated[
    Access, Depends(access("fori.applications:write", "branch_manager", human=True))
]
Region = Annotated[Access, Depends(access("fori.applications:write", "region_manager"))]
HQ = Annotated[Access, Depends(access("fori.applications:read", "recruiter"))]
HQWrite = Annotated[Access, Depends(access("fori.applications:write", "recruiter"))]
OutcomeHuman = Annotated[
    Access, Depends(access("fori.decisions:write", "branch_manager", human=True))
]


async def lead_slots(session: AsyncSession, who: Access) -> list[str]:
    """Slots a shift lead hosts (or, without hosts, slots of the branches they lead)."""
    rows = (
        await session.execute(
            select(Slot.id, Slot.host_user_ids).where(Slot.branch_id.in_(who.lead_branches))
        )
    ).all()
    return [sid for sid, hosts in rows if not hosts or who.user_id in hosts]


async def visible(session: AsyncSession, who: Access, application: Application) -> None:
    """Branch scope of one application: managers by branch, shift leads by their own slots."""
    scope = who.branches("branch_manager")
    if scope is None or set(application.branch_prefs) & scope:
        return
    if who.lead_branches:
        slots = await lead_slots(session, who)
        mine = await session.scalar(
            select(Booking.id).where(
                Booking.application_id == application.id, Booking.slot_id.in_(slots or [""])
            )
        )
        if mine:
            return
    raise Problem(403, "branch-scope-denied", "Outside your branches")


async def load(
    session: AsyncSession, who: Access, application_id: str, *, lock: bool = False
) -> Application:
    application = await get(session, Application, application_id, lock=lock)
    await visible(session, who, application)
    return application


def _phone(applicant: Applicant) -> str:
    if not applicant.phone_enc:
        return ""
    return mask_phone(cipher().decrypt(applicant.tenant_id, applicant.phone_enc))


async def items(
    session: AsyncSession, rows: list[Application], who: Access
) -> list[ApplicationItem]:
    # An applicant can choose several branches. Show the shared record without
    # revealing another branch's allocations, preference or interview slot.
    scope = who.branches("shift_lead")
    applicants = {
        a.id: a
        for a in (
            await session.scalars(
                select(Applicant).where(Applicant.id.in_([r.applicant_id for r in rows]))
            )
        ).all()
    }
    titles = {
        r.id: r.title
        for r in (
            await session.scalars(
                select(Requisition).where(Requisition.id.in_({r.requisition_id for r in rows}))
            )
        ).all()
    }
    branch_ids = {b for r in rows for b in r.branch_prefs if scope is None or b in scope}
    names = {
        b.id: b.name
        for b in (await session.scalars(select(Branch).where(Branch.id.in_(branch_ids)))).all()
    }
    bookings = {
        b.application_id: (b, s)
        for b, s in (
            await session.execute(
                select(Booking, Slot)
                .join(Slot, Slot.id == Booking.slot_id)
                .where(
                    Booking.application_id.in_([r.id for r in rows]),
                    Slot.branch_id.in_(scope) if scope is not None else true(),
                    Booking.status.in_(("held", "booked", "confirmed", "attended", "no_show")),
                )
                .order_by(Booking.created_at)
            )
        ).all()
    }
    out = []
    for r in rows:
        applicant = applicants.get(r.applicant_id)
        booked = bookings.get(r.id)
        out.append(
            ApplicationItem(
                id=r.id,
                applicant_id=r.applicant_id,
                first_name=(applicant.name.split(" ")[0] if applicant and applicant.name else ""),
                phone_masked=_phone(applicant) if applicant else "",
                requisition_id=r.requisition_id,
                title=titles.get(r.requisition_id, ""),
                branch_prefs=[
                    {"id": b, "name": names.get(b, "")} for b in r.branch_prefs if b in branch_ids
                ],
                status=r.status,
                eligible_branch_ids=[
                    b for b in scheduling.eligible_branch_ids(r) if scope is None or b in scope
                ],
                applied_at=r.applied_at,
                source_channel=r.source_channel,
                booking={
                    "id": booked[0].id,
                    "status": booked[0].status,
                    "slot_id": booked[1].id,
                    "starts_at": booked[1].starts_at,
                    "display": slot_display(booked[1].starts_at),
                    "call_flag": booked[0].call_flag,
                }
                if booked
                else None,
                needs_human_check=r.needs_human_check,
                pending_outcome=r.pending_outcome,
                order_key=r.order_key,
            )
        )
    return out


@router.get("/applications", summary="Applications in your scope, in the declared order")
async def list_applications(
    session: TenantDB,
    who: Lead,
    branch_id: str | None = None,
    requisition_id: str | None = None,
    status: Annotated[str | None, Query(max_length=16)] = None,
    q: Annotated[str | None, Query(max_length=60, description="First name")] = None,
    sort: Annotated[str, Query(pattern="^(order|newest)$")] = "order",
    limit: Limit = 20,
    cursor: Cursor = None,
) -> Page[ApplicationItem]:
    stmt = select(Application)
    scope = who.branches("branch_manager")
    if scope is not None:
        lead = await lead_slots(session, who) if who.lead_branches else []
        stmt = stmt.where(
            or_(
                Application.branch_prefs.has_any(array(list(scope) or [""])),
                Application.id.in_(
                    select(Booking.application_id).where(Booking.slot_id.in_(lead or [""]))
                ),
            )
        )
    if branch_id:
        who.require("shift_lead", branch_id)
        stmt = stmt.where(Application.branch_prefs.has_key(branch_id))
    if requisition_id:
        stmt = stmt.where(Application.requisition_id == requisition_id)
    if status:
        stmt = stmt.where(Application.status == status)
    if q:
        stmt = stmt.where(
            Application.applicant_id.in_(select(Applicant.id).where(matches(q, Applicant.name)))
        )
    total = await total_of(session, stmt)
    if sort == "order":
        rows, next_cursor = await paginate_ascending(
            session, stmt, key=Application.order_key, id_=Application.id, limit=limit, cursor=cursor
        )
    else:
        rows, next_cursor = await paginate(
            session,
            stmt,
            created_at=Application.created_at,
            id_=Application.id,
            limit=limit,
            cursor=cursor,
        )
    return Page(items=await items(session, list(rows), who), next_cursor=next_cursor, total=total)


@router.post(
    "/applications",
    status_code=201,
    summary="Walk-in or phone call: an SMS lets the person confirm and apply themselves",
    responses=problem_responses(402),
)
async def register_walk_in(
    body: WalkInIn,
    request: Request,
    response: Response,
    session: TenantDB,
    who: Manager,
    platform: PlatformDep,
) -> dict[str, Any]:
    opening = await get(session, Opening, body.opening_id)
    who.require("branch_manager", opening.branch_id)
    if body.kind == "phone_call":
        return await _send_link(request, response, session, platform, who, opening, body.phone)
    settings = await config.effective(session, opening.branch_id)
    if not settings.branch.walk_in_enabled:
        raise Problem(409, "conflict", "Walk-ins are switched off for this branch")
    e164 = apply.parse_phone(body.phone)
    slot = await session.get(Slot, body.slot_id) if body.slot_id else None
    if slot is not None and slot.branch_id != opening.branch_id:
        raise Problem(422, "validation-error", "Slot of another branch")
    row = await apply.start_session(session, opening=opening, tracking_code=None, channel="web")
    row.step = "walk_in"
    row.phone_hash = phone_keys(who.tenant_id, e164)[0]
    row.answers_partial = {
        "walk_in": {
            "slot_id": slot.id if slot else None,
            "branch_id": opening.branch_id,
            "at": clock.now().isoformat(),
        }
    }
    requisition = await get(session, Requisition, opening.requisition_id)
    branch = await get(session, Branch, opening.branch_id)
    from fori_api.domain.text import render

    text = render(
        "walk_in",
        {
            "sender": await messaging.sender_name(session, platform, who.tenant_id),
            "branch": branch.name,
            "title": requisition.title,
            "apply_url": scheduling.apply_url(
                f"/apply/{opening.slug}?session={row.id}&src=walk_in"
            ),
        },
        (await config.effective(session)).templates.get("walk_in"),
    )
    await platform.notify(
        Notification(
            recipient=Recipient(phone=e164),
            template="fori.walk_in",
            data={"text": text},
            channels=["sms"],
            org_id=who.tenant_id,
            respect_quiet_hours=False,
            idempotency_key=f"{row.id}:walk_in",
        )
    )
    await messaging.record_sms(session, who.tenant_id)
    audit(
        session, who.principal, tenant_id=who.tenant_id, action="walk_in.registered", target=row.id
    )
    return {
        "apply_session_id": row.id,
        "status": "pending_consent",
        "slot_id": slot.id if slot else None,
    }


async def _send_link(
    request: Request,
    response: Response,
    session: AsyncSession,
    platform: Any,
    who: Access,
    opening: Opening,
    phone: str,
) -> dict[str, Any]:
    e164 = apply.parse_phone(phone)
    settings = await config.effective(session, opening.branch_id)
    included, used, wallet = await messaging._sms_budget(session, platform, who.tenant_id)
    if not messaging.sms_allowed("apply_link", included, used, wallet):
        raise Problem(402, "plan-limit-reached", "Plan limit reached", "SMS quota used up")
    await check(
        request,
        response,
        "send_link_branch",
        opening.branch_id,
        slug="send-link-limit",
        quota=(settings.branch.send_link_daily_cap, 86400),
    )
    await check(
        request,
        response,
        "send_link_phone",
        phone_keys(who.tenant_id, e164)[0],
        slug="send-link-limit",
        quota=(1, 86400),
    )
    requisition = await get(session, Requisition, opening.requisition_id)
    branch = await get(session, Branch, opening.branch_id)
    from fori_api.domain.text import render

    text = render(
        "apply_link",
        {
            "sender": await messaging.sender_name(session, platform, who.tenant_id),
            "title": requisition.title,
            "branch": branch.name,
            "apply_url": scheduling.apply_url(f"/j/{opening.slug}?src=phone_call"),
        },
        (await config.effective(session)).templates.get("apply_link"),
    )
    await platform.notify(
        Notification(
            recipient=Recipient(phone=e164),
            template="fori.apply_link",
            data={"text": text},
            channels=["sms"],
            org_id=who.tenant_id,
            respect_quiet_hours=False,
        )
    )
    await messaging.record_sms(session, who.tenant_id)
    audit(
        session, who.principal, tenant_id=who.tenant_id, action="apply_link.sent", target=opening.id
    )
    return {"status": "sent", "phone_masked": mask_phone(e164)}


@router.post(
    "/applications/send-link",
    summary="SMS the apply link to someone who called",
    responses=problem_responses(402, 410),
)
async def send_link(
    body: SendLinkIn,
    request: Request,
    response: Response,
    session: TenantDB,
    who: Manager,
    platform: PlatformDep,
) -> dict[str, Any]:
    opening = await get(session, Opening, body.opening_id)
    who.require("branch_manager", opening.branch_id)
    if opening.status != "open":
        raise Problem(410, "opening-closed", "This opening is closed")
    return await _send_link(request, response, session, platform, who, opening, body.phone)


@router.post(
    "/applications/bulk", summary="Bulk hold, documents or invite; reject only after review"
)
async def bulk(body: BulkIn, session: TenantDB, who: Manager, platform: PlatformDep) -> BulkOut:
    ids = list(dict.fromkeys(body.application_ids))
    if len(ids) != body.expected_count:
        raise Problem(409, "list-changed", "The list changed since it was reviewed", count=len(ids))
    if body.action == "reject" and not body.preview:
        if not who.principal.is_human:
            raise human_required()
        if "fori.decisions:write" not in who.principal.scopes:
            raise Problem(
                403, "insufficient-scope", "Missing scope", required_scope="fori.decisions:write"
            )
    rows = (
        await session.scalars(select(Application).where(Application.id.in_(ids)).with_for_update())
    ).all()
    if len(rows) != len(ids):
        raise Problem(409, "list-changed", "The list changed since it was reviewed")
    results: list[dict[str, Any]] = []
    for application in rows:
        await visible(session, who, application)
        if body.preview:
            results.append(
                {
                    "application_id": application.id,
                    "status": application.status,
                    "would": body.action,
                }
            )
            continue
        try:
            if body.action in ("hold", "reject"):
                decision = await decisions.decide(
                    session,
                    platform,
                    who,
                    application=application,
                    type=body.action,
                    reason_code=body.reason_code,
                    note=body.note,
                )
                results.append(
                    {"application_id": application.id, "result": "ok", "decision_id": decision.id}
                )
            elif body.action == "request_documents":
                branch_id = await decisions.decision_branch(session, application)
                row = await documents.request(
                    session,
                    application=application,
                    doc_types=list(body.doc_types or []),
                    branch_id=branch_id,
                    user_id=who.user_id,
                )
                results.append(
                    {"application_id": application.id, "result": "ok", "request_id": row.id}
                )
            else:
                await _invite(session, application)
                results.append({"application_id": application.id, "result": "ok"})
        except Problem as exc:
            results.append(
                {"application_id": application.id, "result": "skipped", "reason": exc.slug}
            )
    return BulkOut(action=body.action, preview=body.preview, results=results)


@router.get(
    "/applications/{application_id}", summary="Answers, verdicts, bookings, notes, documents"
)
async def get_application(application_id: str, session: TenantDB, who: Lead) -> dict[str, Any]:
    application = await load(session, who, application_id)
    applicant = await get(session, Applicant, application.applicant_id)
    scope = who.branches("shift_lead")
    [item] = await items(session, [application], who)
    requisition = await get(session, Requisition, application.requisition_id)
    bookings = (
        await session.execute(
            select(Booking, Slot)
            .join(Slot, Slot.id == Booking.slot_id)
            .where(
                Booking.application_id == application.id,
                Slot.branch_id.in_(scope) if scope is not None else true(),
            )
            .order_by(Booking.created_at)
        )
    ).all()
    notes = (
        await session.scalars(
            select(Note).where(Note.application_id == application.id).order_by(Note.created_at)
        )
    ).all()
    docs = (
        await session.scalars(
            select(DocumentRequest).where(
                DocumentRequest.application_id == application.id,
                DocumentRequest.branch_id.in_(scope) if scope is not None else true(),
            )
        )
    ).all()
    offer = await session.scalar(
        select(Offer)
        .where(
            Offer.application_id == application.id,
            Offer.branch_id.in_(scope) if scope is not None else true(),
        )
        .order_by(Offer.created_at.desc())
    )
    decided = (
        await session.scalars(
            select(Decision)
            .where(
                Decision.application_id == application.id,
                Decision.branch_id.in_(scope) if scope is not None else true(),
            )
            .order_by(Decision.decided_at)
        )
    ).all()
    from fori_api.services import offers as offer_service

    return {
        **item.model_dump(),
        "name": applicant.name,
        "legal_age_band": applicant.legal_age_band,
        "shift_availability": application.shift_availability,
        "shifts": requisition.shifts,
        "answers": application.answers,
        "verdicts": [v for v in application.verdicts if scope is None or v["branch_id"] in scope],
        "rule_set_version": application.rule_set_version,
        "answers_fixed": application.answers_fixed,
        "bookings": [
            {
                "id": b.id,
                "status": b.status,
                "slot_id": s.id,
                "kind": s.kind,
                "starts_at": s.starts_at,
                "display": slot_display(s.starts_at),
                "checked_in_at": b.checked_in_at,
                "late": b.late,
                "confirmation": b.confirmation_answer,
                "call_flag": b.call_flag,
                "cancel_reason": b.cancel_reason,
            }
            for b, s in bookings
        ],
        "notes": [NoteOut.model_validate(n, from_attributes=True).model_dump() for n in notes],
        "document_requests": [documents.view(d, staff=True) for d in docs],
        "offer": await offer_service.view(session, offer) if offer else None,
        "decisions": [
            {
                "id": d.id,
                "type": d.type,
                "reason_code": d.reason_code,
                "decided_by": d.decided_by,
                "decided_at": d.decided_at,
                "undone_at": d.undone_at,
                "can_undo": bool(
                    d.decided_by == who.user_id
                    and who.principal.is_human
                    and who.can("branch_manager", d.branch_id)
                    and not d.messaged
                    and not d.undone_at
                    and application.pending_outcome != "sent"
                    and clock.now() <= d.decided_at + decisions.UNDO_WINDOW
                    and not (offer and offer.status in ("sent", "accepted"))
                ),
                "synced_from_offline": d.synced_from_offline,
            }
            for d in decided
        ],
        "transfer_offer": application.transfer_offer,
        "kadr_transferred": who.can("recruiter") and "kadr_transferred" in application.labels,
        "can": {
            "decide": who.can("branch_manager", (application.branch_prefs or [""])[0]),
            "call": bool(applicant.phone_enc) and who.principal.is_human,
            "review_offer": bool(
                offer
                and offer.status == "draft"
                and not application.pending_outcome
                and who.principal.is_human
                and offer_service.may_send(
                    who, offer.branch_id, (await config.effective(session)).offer_policy.sender
                )
            ),
            "kadr_transfer": who.can("recruiter") and kadr.available(application, applicant),
        },
    }


@router.get(
    "/applications/{application_id}/timeline", summary="Messages, bookings, verdicts, decisions"
)
async def timeline(application_id: str, session: TenantDB, who: Lead) -> list[dict[str, Any]]:
    application = await load(session, who, application_id)
    events: list[dict[str, Any]] = [
        {
            "at": application.applied_at,
            "kind": "applied",
            "detail": {"source": application.source_channel},
        }
    ]
    verdicts = await session.scalars(
        select(EligibilityResult).where(EligibilityResult.application_id == application.id)
    )
    events.extend(
        {
            "at": row.evaluated_at,
            "kind": "verdict",
            "detail": {
                "trigger": row.trigger,
                "rule_set_version": row.rule_set_version,
                "verdicts": row.verdicts,
            },
        }
        for row in verdicts.all()
    )
    bookings = await session.execute(
        select(Booking, Slot)
        .join(Slot, Slot.id == Booking.slot_id)
        .where(Booking.application_id == application.id)
    )
    for b, s in bookings.all():
        events.append(
            {
                "at": b.created_at,
                "kind": f"booking.{b.status}",
                "detail": {"slot": slot_display(s.starts_at)},
            }
        )
        if b.checked_in_at:
            events.append({"at": b.checked_in_at, "kind": "checked_in", "detail": {"late": b.late}})
    decided = await session.scalars(
        select(Decision).where(Decision.application_id == application.id)
    )
    events.extend(
        {
            "at": d.decided_at,
            "kind": f"decision.{d.type}",
            "detail": {"reason_code": d.reason_code, "undone": d.undone_at is not None},
        }
        for d in decided.all()
    )
    messages = await session.scalars(
        select(ScheduledMessage).where(ScheduledMessage.application_id == application.id)
    )
    events.extend(
        {"at": m.sent_at or m.due_at, "kind": f"message.{m.kind}", "detail": {"status": m.status}}
        for m in messages.all()
    )
    return sorted(events, key=lambda e: e["at"])


@router.post(
    "/applications/{application_id}/decisions",
    status_code=201,
    summary="offer / trial / hold / reject — only a person; reject needs fori.decisions:write",
)
async def decide(
    application_id: str,
    body: DecisionIn,
    session: TenantDB,
    who: HumanManager,
    platform: PlatformDep,
) -> DecisionOut:
    needed = {"reject": "fori.decisions:write", "offer": "fori.offers:write"}.get(body.type)
    if needed and needed not in who.principal.scopes:
        raise Problem(403, "insufficient-scope", "Missing scope", required_scope=needed)
    application = await load(session, who, application_id, lock=True)
    decision = await decisions.decide(
        session,
        platform,
        who,
        application=application,
        type=body.type,
        reason_code=body.reason_code,
        note=body.note,
    )
    return DecisionOut(
        id=decision.id,
        application_id=application.id,
        type=decision.type,
        reason_code=decision.reason_code,
        decided_by=decision.decided_by,
        decided_at=decision.decided_at,
        previous_status=decision.previous_status,
        application_status=application.status,
        undo_until=decision.decided_at + decisions.UNDO_WINDOW,
        draft_offer_id=session.info.pop("draft_offer", None),
        outcome_due_at=application.outcome_due_at if body.type == "reject" else None,
    )


@router.post("/decisions/{decision_id}/undo", summary="Undo within 10 minutes if nothing was sent")
async def undo_decision(decision_id: str, session: TenantDB, who: HumanManager) -> dict[str, Any]:
    decision = await get(session, Decision, decision_id, lock=True)
    application = await decisions.undo(session, who, decision)
    audit(
        session,
        who.principal,
        tenant_id=who.tenant_id,
        action="decision.undone",
        target=decision.id,
    )
    return {
        "decision_id": decision.id,
        "undone_at": decision.undone_at,
        "application_status": application.status,
    }


@router.post("/applications/{application_id}/notes", status_code=201, summary="Text or voice note")
async def add_note(
    application_id: str, body: NoteIn, session: TenantDB, who: LeadWrite, platform: PlatformDep
) -> NoteOut:
    application = await load(session, who, application_id)
    note = Note(
        id=new_id("nte"),
        tenant_id=who.tenant_id,
        application_id=application.id,
        author_id=who.user_id,
        body=body.body,
        voice_file_id=body.voice_file_id,
        transcript_status="none",
    )
    if body.voice_file_id:
        text = await platform.transcribe_audio(file_id=body.voice_file_id)
        if text:
            note.body = (f"{body.body}\n" if body.body else "") + text
            note.transcript_status = "done"
        else:
            note.transcript_status = "pending"  # transcribed when Core ai is back (spec §7)
    session.add(note)
    await session.flush()
    return NoteOut.model_validate(note, from_attributes=True)


@router.post(
    "/applications/{application_id}/document-requests",
    status_code=201,
    summary="Request declared documents (only after an offer or trial decision)",
)
async def request_documents(
    application_id: str, body: DocumentRequestIn, session: TenantDB, who: Manager
) -> dict[str, Any]:
    application = await load(session, who, application_id, lock=True)
    branch_id = await decisions.decision_branch(session, application)
    who.require("branch_manager", branch_id)
    row = await documents.request(
        session,
        application=application,
        doc_types=list(body.doc_types),
        branch_id=branch_id,
        user_id=who.user_id,
        due_days=body.due_days,
    )
    audit(
        session, who.principal, tenant_id=who.tenant_id, action="documents.requested", target=row.id
    )
    return documents.view(row, staff=True)


async def _invite(session: AsyncSession, application: Application) -> None:
    if application.status not in ("eligible", "waitlisted") and not (
        application.status == "booked" and application.rebook_allowed
    ):
        raise Problem(409, "invalid-transition", "Only eligible applicants without a booking")
    if await scheduling.active_booking(session, application.id) is not None:
        raise Problem(409, "active-booking-exists", "An active booking already exists")
    if application.invites_to_book >= 2:
        raise Problem(409, "conflict", "At most two invitations")
    application.invites_to_book += 1
    portal_token = await tokens.issue(session, application, "portal")
    branch_id = (scheduling.eligible_branch_ids(application) or application.branch_prefs)[0]
    branch = await session.get(Branch, branch_id)
    await messaging.queue(
        session,
        application=application,
        kind="invite_to_book",
        variables={
            "branch": branch.name if branch else "",
            "portal_url": scheduling.apply_url(f"/me/{portal_token}"),
        },
        key=f"{application.id}:invite:{application.invites_to_book}",
        ref_id=application.id,
    )


@router.post(
    "/applications/{application_id}/invite-to-book", summary="SMS a booking link (at most twice)"
)
async def invite_to_book(application_id: str, session: TenantDB, who: Manager) -> dict[str, Any]:
    application = await load(session, who, application_id, lock=True)
    await _invite(session, application)
    return {"application_id": application.id, "invites_to_book": application.invites_to_book}


@router.post(
    "/applications/{application_id}/transfer",
    summary="Propose another branch or requisition; runs only if the applicant accepts",
    responses=problem_responses(410),
)
async def transfer(
    application_id: str, body: TransferIn, session: TenantDB, who: Region
) -> dict[str, Any]:
    application = await load(session, who, application_id, lock=True)
    who.require("region_manager", body.branch_id)
    requisition_id = body.requisition_id or application.requisition_id
    opening = await session.scalar(
        select(Opening).where(
            Opening.requisition_id == requisition_id,
            Opening.branch_id == body.branch_id,
            Opening.status == "open",
        )
    )
    if opening is None:
        raise Problem(410, "opening-closed", "No open ad for that branch")
    application.transfer_offer = {
        "branch_id": body.branch_id,
        "requisition_id": requisition_id,
        "by": who.user_id,
    }
    branch = await get(session, Branch, body.branch_id)
    portal_token = await tokens.issue(session, application, "portal")
    await messaging.queue(
        session,
        application=application,
        kind="transfer_offer",
        variables={
            "branch": branch.name,
            "portal_url": scheduling.apply_url(f"/me/{portal_token}"),
        },
        key=f"{application.id}:transfer:{body.branch_id}:{requisition_id}",
        ref_id=application.id,
    )
    return {"application_id": application.id, "transfer_offer": application.transfer_offer}


@router.post(
    "/applications/{application_id}/call",
    summary="The real number for dialling (tel:, 60 s); recorded in audit",
    responses=problem_responses(410),
)
async def call(
    application_id: str, session: TenantDB, who: Lead, response: Response
) -> dict[str, Any]:
    if not who.principal.is_human:
        raise human_required()
    application = await load(session, who, application_id)
    applicant = await get(session, Applicant, application.applicant_id)
    if not applicant.phone_enc:
        raise Problem(410, "conflict", "No phone number kept for this applicant")
    phone = cipher().decrypt(applicant.tenant_id, applicant.phone_enc)
    audit(
        session,
        who.principal,
        tenant_id=who.tenant_id,
        action="applicant.called",
        target=application.id,
    )
    # A number reveal is not proof of contact. The manager explicitly completes the task.
    response.headers["Cache-Control"] = "private, no-store"
    return {"tel": f"tel:{phone}", "expires_in": 60}


@router.get(
    "/applications/{application_id}/kadr-jobs",
    summary="List Kadr jobs available to the consenting applicant's organization",
)
async def kadr_jobs(
    application_id: str, session: TenantDB, who: HQ, platform: PlatformDep
) -> list[KadrJob]:
    application = await load(session, who, application_id)
    await kadr.check(session, application)
    return await kadr.jobs(platform, application.tenant_id)


@router.get(
    "/applications/{application_id}/kadr-job-search",
    summary="Search the organization's available Kadr jobs by title, newest first",
)
async def search_kadr_jobs(
    application_id: str,
    session: TenantDB,
    who: HQ,
    platform: PlatformDep,
    q: Annotated[str | None, Query(max_length=100)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: Annotated[str | None, Query(min_length=1, max_length=512)] = None,
) -> KadrJobPage:
    """Reuse next_cursor with the same query. Searching does not grant access or refer anyone."""
    application = await load(session, who, application_id)
    await kadr.check(session, application)
    return await kadr.search_jobs(platform, application.tenant_id, q=q, limit=limit, cursor=cursor)


@router.post(
    "/applications/{application_id}/kadr-transfer",
    summary="Hand over to Kadr for an HQ role (with the applicant's consent, if Kadr is enabled)",
)
async def kadr_transfer(
    application_id: str,
    session: TenantDB,
    who: HQWrite,
    platform: PlatformDep,
    body: KadrTransferIn | None = None,
) -> dict[str, Any]:
    application = await load(session, who, application_id, lock=True)
    result = await kadr.transfer(
        session,
        platform,
        application,
        job_id=body.job_id if body else None,
        key=f"fori-transfer-{application.id}",
    )
    audit(
        session,
        who.principal,
        tenant_id=who.tenant_id,
        action="application.kadr_transferred",
        target=application.id,
        details=result,
    )
    return result


@router.get("/applicants/{applicant_id}", summary="One person's history across requisitions")
async def get_applicant(applicant_id: str, session: TenantDB, who: HQ) -> dict[str, Any]:
    applicant = await get(session, Applicant, applicant_id)
    rows = (
        await session.scalars(
            select(Application)
            .where(Application.applicant_id == applicant.id)
            .order_by(Application.applied_at.desc())
        )
    ).all()
    return {
        "id": applicant.id,
        "first_name": applicant.name.split(" ")[0] if applicant.name else "",
        "phone_masked": _phone(applicant),
        "legal_age_band": applicant.legal_age_band,
        "pool_opt_in": applicant.pool_opt_in,
        "applications": [i.model_dump() for i in await items(session, list(rows), who)],
    }


@router.post("/uploads", status_code=201, summary="Upload URL for a voice note (Core files)")
async def create_upload(
    body: UploadIn, session: TenantDB, who: LeadWrite, platform: PlatformDep
) -> dict[str, Any]:
    upload = await platform.create_upload(
        filename=body.filename,
        content_type=body.content_type,
        size=body.size,
        purpose="fori_voice_note",
        org_id=who.tenant_id,
    )
    return upload.model_dump()


# --- outcomes and reviews -----------------------------------------------------------------------


@router.get("/outcomes/pending", summary="Outcome messages ready for a person to confirm")
async def pending_outcomes(
    session: TenantDB, who: ManagerRead, platform: PlatformDep
) -> dict[str, Any]:
    from fori_api.domain.text import render

    stmt = select(Application).where(Application.pending_outcome == "ready")
    scope = who.branches("branch_manager")
    if scope is not None:
        stmt = stmt.where(Application.branch_prefs.has_any(array(list(scope) or [""])))
    rows = list((await session.scalars(stmt.order_by(Application.outcome_due_at))).all())
    preview = render(
        "outcome",
        {
            "sender": await messaging.sender_name(session, platform, who.tenant_id),
            "portal_url": scheduling.apply_url("/me/…"),
        },
        (await config.effective(session)).templates.get("outcome"),
    )
    return {
        "count": len(rows),
        "items": [i.model_dump() for i in await items(session, rows, who)],
        "preview": preview,
    }


@router.post("/outcomes/confirm", summary="Send the reviewed outcome messages (a person confirms)")
async def confirm_outcomes(
    body: OutcomeConfirmIn, session: TenantDB, who: OutcomeHuman
) -> dict[str, Any]:
    return await decisions.confirm_outcomes(
        session, who, application_ids=body.application_ids, expected_count=body.expected_count
    )


@router.get("/review-requests", summary="Human review queue (answer within 3 working days)")
async def review_requests(
    session: TenantDB,
    who: HQ,
    status: Annotated[str, Query(pattern="^(open|resolved|escalated|all)$")] = "open",
) -> list[dict[str, Any]]:
    stmt = select(ReviewRequest).order_by(ReviewRequest.due_at)
    if status != "all":
        stmt = stmt.where(ReviewRequest.status == status)
    rows = (await session.scalars(stmt)).all()
    apps = {
        a.id: a
        for a in (
            await session.scalars(
                select(Application).where(Application.id.in_([r.application_id for r in rows]))
            )
        ).all()
    }
    listed = await items(session, list(apps.values()), who)
    by_id = {i.id: i for i in listed}
    return [
        {
            "id": r.id,
            "application": by_id[r.application_id].model_dump()
            if r.application_id in by_id
            else None,
            "reason": r.reason,
            "status": r.status,
            "due_at": r.due_at,
            "overdue": r.due_at < clock.now() and r.status != "resolved",
            "answer": r.answer,
            "outcome": r.outcome,
        }
        for r in rows
    ]


@router.post(
    "/review-requests/{review_id}/resolve", summary="Answer the review (the applicant is told)"
)
async def resolve_review(
    review_id: str, body: ReviewResolveIn, session: TenantDB, who: HQWrite
) -> dict[str, Any]:
    if not who.principal.is_human:
        raise human_required()
    review = await get(session, ReviewRequest, review_id, lock=True)
    if review.status == "resolved":
        raise Problem(409, "invalid-transition", "Already resolved")
    application = await get(session, Application, review.application_id, lock=True)
    if body.outcome == "eligible":
        targets = set(body.branch_ids or application.branch_prefs)
        application.verdicts = [
            {
                **v,
                "result": "eligible",
                "candidate_text": "یک نفر درخواستتان را دوباره بررسی کرد و شرایط را دارید.",
                "rule_type": "human_review",
            }
            if v["branch_id"] in targets
            else v
            for v in application.verdicts
        ]
        if application.status in ("not_eligible", "needs_review"):
            await set_status(session, application, "eligible")
        elif application.status == "rejected":
            raise Problem(
                409, "invalid-transition", "A rejected application cannot be reopened here"
            )
    review.status = "resolved"
    review.answer = body.answer
    review.outcome = body.outcome
    review.reviewer_id = who.user_id
    review.resolved_at = clock.now()
    for task in (
        await session.scalars(
            select(Task).where(Task.ref == review.id, Task.kind == "human_review")
        )
    ).all():
        task.status = "done"
        task.completed_by = who.user_id
        task.completed_at = clock.now()
    portal_token = await tokens.issue(session, application, "portal")
    await messaging.queue(
        session,
        application=application,
        kind="review_answer",
        variables={
            "answer": body.answer[:200],
            "portal_url": scheduling.apply_url(f"/me/{portal_token}"),
        },
        key=f"{review.id}:answer",
        ref_id=review.id,
    )
    audit(
        session, who.principal, tenant_id=who.tenant_id, action="review.resolved", target=review.id
    )
    return {
        "id": review.id,
        "status": review.status,
        "outcome": review.outcome,
        "application_status": application.status,
    }
