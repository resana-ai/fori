"""Offers: drafts, the ready-to-send queue, sending (people only), templates, batches, hires."""

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Header, Query, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select

from fori_api import clock
from fori_api.access import Access, access
from fori_api.concurrency import check_if_match, set_etag
from fori_api.deps import PlatformDep, TenantDB
from fori_api.errors import Problem, problem_responses
from fori_api.idempotency import IdempotentRoute
from fori_api.ids import new_id
from fori_api.models.candidates import Applicant, Application
from fori_api.models.decisions import DocumentRequest, Offer, OfferBatch, OfferTemplate
from fori_api.models.org import Branch
from fori_api.schemas.common import PlausibleDate, kept
from fori_api.schemas.hiring import PayIn
from fori_api.services import config, offers
from fori_api.services.common import cipher, get
from fori_api.services.events import audit

router = APIRouter(tags=["offers"], route_class=IdempotentRoute)

ManagerRead = Annotated[Access, Depends(access("fori.offers:write", "branch_manager"))]
Manager = Annotated[Access, Depends(access("fori.offers:write", "branch_manager"))]
HumanSender = Annotated[Access, Depends(access("fori.offers:write", "branch_manager", human=True))]
HQ = Annotated[Access, Depends(access("fori.offers:write", "recruiter"))]
HiresRead = Annotated[Access, Depends(access("fori.hires:read", "admin", service=True))]
IfMatch = Annotated[str | None, Header(description="ETag of the copy you edited")]
ContractType = Literal["full_time", "part_time", "seasonal", "temporary"]


class In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class DraftIn(In):
    template_id: str | None = None
    shift_key: str | None = None
    pay: PayIn | None = None
    start_date: PlausibleDate | None = None
    response_hours: int | None = Field(None, ge=12, le=168)
    contract_type: ContractType | None = None


class OfferPatch(In):
    shift_key: str | None = None
    pay: PayIn | None = None
    start_date: PlausibleDate | None = None
    response_hours: int | None = Field(None, ge=12, le=168)
    contract_type: ContractType | None = None


def _sms_only() -> list[Literal["sms", "bale", "telegram"]]:
    return ["sms"]


class SendIn(In):
    offer_ids: list[str] = Field(min_length=1, max_length=100)
    channels: list[Literal["sms", "bale", "telegram"]] = Field(
        default_factory=_sms_only, min_length=1, max_length=3
    )
    reviewed: dict[str, str] | None = Field(
        None,
        max_length=100,
        description="Offer revisions. Changed terms or channels invalidate review.",
    )
    expected_count: int = Field(ge=1, le=100)
    batch_id: str | None = None
    step_up_otp_id: str | None = None
    step_up_code: str | None = Field(None, max_length=8)


class ExtendIn(In):
    hours: int | None = Field(None, ge=12, le=168)


class TemplateIn(In):
    name: str = Field(min_length=2, max_length=120)
    contract_type: ContractType
    response_hours: int = Field(48, ge=12, le=168)
    body: str = Field("", max_length=4000)
    is_default: bool = False


class TemplatePatch(In):
    name: str | None = Field(None, min_length=2, max_length=120)
    contract_type: ContractType | None = None
    response_hours: int | None = Field(None, ge=12, le=168)
    body: str | None = Field(None, max_length=4000)
    is_default: bool | None = None

    _kept = field_validator("name", "contract_type", "response_hours", "body", "is_default")(kept)


def _template_out(row: OfferTemplate) -> dict[str, Any]:
    return {
        "id": row.id,
        "name": row.name,
        "contract_type": row.contract_type,
        "response_hours": row.response_hours,
        "body": row.body,
        "is_default": row.is_default,
        "variables": ["role", "branch", "shift", "pay", "start", "deadline"],
        "version": row.version,
    }


async def _offer(session: Any, who: Access, offer_id: str, *, lock: bool = False) -> Offer:
    offer = await get(session, Offer, offer_id, lock=lock)
    who.require("branch_manager", offer.branch_id)
    return offer


@router.get("/offers", summary="Ready-to-send drafts and sent offers")
async def list_offers(
    session: TenantDB,
    who: ManagerRead,
    platform: PlatformDep,
    application_id: str | None = None,
    status: Annotated[
        str | None, Query(pattern="^(draft|sent|accepted|declined|expired|withdrawn)$")
    ] = None,
    branch_id: str | None = None,
    batch_id: str | None = None,
    ready: Annotated[bool, Query(description="Drafts this person may send (offer_policy)")] = False,
) -> list[dict[str, Any]]:
    stmt = select(Offer)
    scope = who.branches("branch_manager")
    if scope is not None:
        stmt = stmt.where(Offer.branch_id.in_(scope))
    if ready:
        stmt = stmt.where(Offer.status == "draft")
    if application_id:
        stmt = stmt.where(Offer.application_id == application_id)
    if status:
        stmt = stmt.where(Offer.status == status)
    if branch_id:
        stmt = stmt.where(Offer.branch_id == branch_id)
    batch = None
    if batch_id:
        batch = await get(session, OfferBatch, batch_id)
        if ready and batch.status != "draft":
            return []
        stmt = stmt.where(Offer.id.in_(batch.offer_ids or [""]))
    rows = (await session.scalars(stmt.order_by(Offer.created_at.desc()).limit(200))).all()
    if ready:
        policy = (await config.effective(session)).offer_policy.sender
        rows = [
            r for r in rows if r.status == "draft" and offers.may_send(who, r.branch_id, policy)
        ]
        snapshots = await offers.reviews(session, platform, rows, batch=batch)
        return [
            {**await offers.view(session, r), "review": snapshots[r.id].preview}
            for r in rows
            if r.id in snapshots
        ]
    return [await offers.view(session, r) for r in rows]


@router.post(
    "/applications/{application_id}/offers",
    status_code=201,
    summary="Draft an offer from a template (lands in «ready to send»)",
)
async def draft_offer(
    application_id: str, body: DraftIn, session: TenantDB, who: Manager, response: Response
) -> dict[str, Any]:
    application = await get(session, Application, application_id, lock=True)
    offer = await offers.draft(
        session,
        who,
        application=application,
        template_id=body.template_id,
        shift_key=body.shift_key,
        pay=body.pay.model_dump(exclude={"basis"}) if body.pay else None,
        start_date=body.start_date,
        response_hours=body.response_hours,
        contract_type=body.contract_type,
    )
    set_etag(response, offer.version)
    return await offers.view(session, offer)


@router.post(
    "/offers/send",
    summary="Send a reviewed list — only a person; more than 20 needs a one-time code",
    responses=problem_responses(409),
)
async def send_offers(
    body: SendIn, session: TenantDB, who: HumanSender, platform: PlatformDep
) -> dict[str, Any]:
    batch = await get(session, OfferBatch, body.batch_id, lock=True) if body.batch_id else None
    if batch is not None and (
        batch.status != "draft"
        or set(batch.offer_ids) != set(body.offer_ids)
        or set(batch.channels) != set(body.channels)
    ):
        raise Problem(409, "list-changed", "The list changed since it was reviewed")
    return await offers.send(
        session,
        platform,
        who,
        offer_ids=body.offer_ids,
        channels=list(body.channels),
        expected_count=body.expected_count,
        reviewed=body.reviewed,
        step_up_otp_id=body.step_up_otp_id,
        step_up_code=body.step_up_code,
        batch=batch,
    )


@router.get("/offers/{offer_id}", summary="One offer")
async def get_offer(
    offer_id: str, session: TenantDB, who: ManagerRead, response: Response
) -> dict[str, Any]:
    offer = await _offer(session, who, offer_id)
    set_etag(response, offer.version)
    return await offers.view(session, offer)


@router.patch(
    "/offers/{offer_id}", summary="Edit a draft (If-Match)", responses=problem_responses(412, 428)
)
async def update_offer(
    offer_id: str,
    body: OfferPatch,
    session: TenantDB,
    who: Manager,
    response: Response,
    if_match: IfMatch = None,
) -> dict[str, Any]:
    import json

    offer = await _offer(session, who, offer_id, lock=True)
    check_if_match(if_match, offer.version)
    if offer.status != "draft":
        raise Problem(409, "invalid-transition", "Only drafts can be edited")
    if body.shift_key is not None:
        application = await get(session, Application, offer.application_id)
        from fori_api.models.hiring import Requisition

        requisition = await get(session, Requisition, application.requisition_id)
        shift = next((s for s in requisition.shifts if s["key"] == body.shift_key), None)
        if shift is None:
            raise Problem(422, "validation-error", "Unknown shift")
        offer.shift = shift
    if body.pay is not None:
        offer.pay_enc = cipher().encrypt(
            offer.tenant_id, json.dumps(body.pay.model_dump(exclude={"basis"}))
        )
    if body.start_date is not None:
        if body.start_date < clock.now().date():
            raise Problem(422, "validation-error", "Start date in the past")
        offer.start_date = body.start_date
    if body.response_hours is not None:
        offer.response_hours = body.response_hours
    if body.contract_type is not None:
        offer.contract_type = body.contract_type
    offer.version += 1
    set_etag(response, offer.version)
    return await offers.view(session, offer)


@router.post("/offers/{offer_id}/withdraw", summary="Withdraw before acceptance (a polite message)")
async def withdraw_offer(offer_id: str, session: TenantDB, who: Manager) -> dict[str, Any]:
    offer = await _offer(session, who, offer_id, lock=True)
    await offers.withdraw(session, offer)
    audit(
        session, who.principal, tenant_id=who.tenant_id, action="offer.withdrawn", target=offer.id
    )
    return await offers.view(session, offer)


@router.post("/offers/{offer_id}/extend", summary="Extend the deadline once")
async def extend_offer(
    offer_id: str, body: ExtendIn, session: TenantDB, who: Manager
) -> dict[str, Any]:
    offer = await _offer(session, who, offer_id, lock=True)
    await offers.extend(session, offer, body.hours)
    return await offers.view(session, offer)


@router.post("/offers/{offer_id}/confirm-start", summary="They started (fori.candidate.started)")
async def confirm_start(offer_id: str, session: TenantDB, who: Manager) -> dict[str, Any]:
    offer = await _offer(session, who, offer_id, lock=True)
    await offers.confirm_start(session, offer, started=True, who=who)
    return await offers.view(session, offer)


@router.post("/offers/{offer_id}/no-start", summary="They did not start (HQ gets a reopen task)")
async def no_start(offer_id: str, session: TenantDB, who: Manager) -> dict[str, Any]:
    offer = await _offer(session, who, offer_id, lock=True)
    await offers.confirm_start(session, offer, started=False, who=who)
    return await offers.view(session, offer)


@router.get("/offers/{offer_id}/pdf", summary="PDF copy for the applicant to keep (not a contract)")
async def offer_pdf(
    offer_id: str, session: TenantDB, who: ManagerRead, platform: PlatformDep
) -> dict[str, Any]:
    offer = await _offer(session, who, offer_id)
    view = await offers.view(session, offer)
    file_id = await platform.render_document(
        template="fori.offer_letter",
        data={k: view[k] for k in ("role_title", "shift_label", "start_display", "contract_type")}
        | {"branch": view["branch"]["name"], "pay": view["pay"]["display"]},
        fmt="pdf",
        org_id=who.tenant_id,
    )
    url = await platform.file_url(file_id, ttl_seconds=300, org_id=who.tenant_id)
    return {"file_id": file_id, "url": url}


@router.get(
    "/offer-batches/{batch_id}", summary="A draft batch (e.g. from the send_offer MCP tool)"
)
async def get_batch(batch_id: str, session: TenantDB, who: ManagerRead) -> dict[str, Any]:
    batch = await get(session, OfferBatch, batch_id)
    rows = (await session.scalars(select(Offer).where(Offer.id.in_(batch.offer_ids or [""])))).all()
    for row in rows:
        who.require("branch_manager", row.branch_id)
    return {
        "id": batch.id,
        "status": batch.status,
        "created_by": {
            "type": batch.created_by_type,
            "id": batch.created_by_id,
            "agent": batch.agent,
        },
        "channels": batch.channels,
        "offers": [await offers.view(session, r) for r in rows],
        "expected_count": len(batch.offer_ids),
        "step_up_required": len(batch.offer_ids) > offers.STEP_UP_ABOVE,
    }


@router.post(
    "/offer-batches/{batch_id}/discard", summary="Discard a draft batch (offers stay drafts)"
)
async def discard_batch(batch_id: str, session: TenantDB, who: Manager) -> dict[str, Any]:
    batch = await get(session, OfferBatch, batch_id, lock=True)
    if batch.status != "draft":
        raise Problem(409, "invalid-transition", "Not allowed in the current status")
    rows = (
        await session.scalars(
            select(Offer).where(Offer.id.in_(batch.offer_ids)).order_by(Offer.id).with_for_update()
        )
    ).all()
    for offer in rows:
        who.require("branch_manager", offer.branch_id)
    batch.status = "discarded"
    for offer in rows:
        if offer.batch_id == batch.id:
            offer.batch_id = None
    return {"id": batch.id, "status": batch.status}


@router.get("/offer-templates", summary="Offer templates")
async def list_templates(session: TenantDB, who: ManagerRead) -> list[dict[str, Any]]:
    rows = (await session.scalars(select(OfferTemplate).order_by(OfferTemplate.name))).all()
    return [_template_out(r) for r in rows]


@router.post("/offer-templates", status_code=201, summary="Create an offer template")
async def create_template(
    body: TemplateIn, session: TenantDB, who: HQ, response: Response
) -> dict[str, Any]:
    if body.is_default:
        for row in (
            await session.scalars(select(OfferTemplate).where(OfferTemplate.is_default.is_(True)))
        ).all():
            row.is_default = False
    row = OfferTemplate(id=new_id("oft"), tenant_id=who.tenant_id, **body.model_dump())
    session.add(row)
    await session.flush()
    set_etag(response, row.version)
    return _template_out(row)


@router.patch(
    "/offer-templates/{template_id}",
    summary="Edit an offer template (If-Match)",
    responses=problem_responses(412, 428),
)
async def update_template(
    template_id: str,
    body: TemplatePatch,
    session: TenantDB,
    who: HQ,
    response: Response,
    if_match: IfMatch = None,
) -> dict[str, Any]:
    row = await get(session, OfferTemplate, template_id, lock=True)
    check_if_match(if_match, row.version)
    changes = body.model_dump(exclude_unset=True)
    if changes.get("is_default"):
        for other in (
            await session.scalars(select(OfferTemplate).where(OfferTemplate.is_default.is_(True)))
        ).all():
            other.is_default = False
    for key, value in changes.items():
        setattr(row, key, value)
    row.version += 1
    set_etag(response, row.version)
    return _template_out(row)


# --- hires --------------------------------------------------------------------------------------


@router.get("/hires", summary="Hires by start date and branch")
async def list_hires(
    session: TenantDB,
    who: HiresRead,
    from_date: Annotated[PlausibleDate | None, Query(alias="from")] = None,
    to_date: Annotated[PlausibleDate | None, Query(alias="to")] = None,
    branch_id: str | None = None,
) -> list[dict[str, Any]]:
    stmt = select(Offer).where(Offer.status == "accepted")
    if from_date:
        stmt = stmt.where(Offer.start_date >= from_date)
    if to_date:
        stmt = stmt.where(Offer.start_date <= to_date)
    if branch_id:
        stmt = stmt.where(Offer.branch_id == branch_id)
    rows = (await session.scalars(stmt.order_by(Offer.start_date))).all()
    if who.is_service:
        granted = {
            a.id
            for a in (
                await session.scalars(
                    select(Application).where(
                        Application.id.in_([r.application_id for r in rows]),
                        Application.grant_id.is_not(None),
                    )
                )
            ).all()
        }
        rows = [r for r in rows if r.application_id in granted]
    return [
        {
            "application_id": r.application_id,
            "offer_id": r.id,
            "branch_id": r.branch_id,
            "opening_id": r.opening_id,
            "role_title": r.role_title,
            "start_date": r.start_date,
            "start_status": r.start_status,
            "accepted_at": r.accepted_at,
        }
        for r in rows
    ]


@router.get(
    "/hires/{application_id}",
    summary="Hand-over package (name, phone, branch, role, shift, start, pay, document file ids)",
)
async def hire_package(application_id: str, session: TenantDB, who: HiresRead) -> dict[str, Any]:
    application = await get(session, Application, application_id)
    if application.status != "hired":
        raise Problem(404, "not-found", "Not a hire")
    if who.is_service and not application.grant_id:
        raise Problem(403, "forbidden", "No grant from the applicant for this hand-over")
    offer = await session.scalar(
        select(Offer).where(Offer.application_id == application.id, Offer.status == "accepted")
    )
    applicant = await get(session, Applicant, application.applicant_id)
    if offer is None:
        raise Problem(404, "not-found", "Not a hire")
    branch = await get(session, Branch, offer.branch_id)
    files = [
        {
            "doc_type": i["doc_type"],
            "file_ids": [f["file_id"] for f in i["files"] if f["scan"] == "clean"],
        }
        for d in (
            await session.scalars(
                select(DocumentRequest).where(DocumentRequest.application_id == application.id)
            )
        ).all()
        for i in d.items
        if i["status"] == "accepted"
    ]
    audit(
        session,
        who.principal,
        tenant_id=who.tenant_id,
        action="hire.package_read",
        target=application.id,
        details={"grant_id": application.grant_id},
    )
    view = await offers.view(session, offer)
    return {
        "application_id": application.id,
        "grant_id": application.grant_id,
        "name": applicant.name,
        "phone": cipher().decrypt(applicant.tenant_id, applicant.phone_enc)
        if applicant.phone_enc
        else None,
        "branch": {"id": branch.id, "name": branch.name, "code": branch.code},
        "role_title": offer.role_title,
        "shift": offer.shift,
        "start_date": offer.start_date,
        "start_status": offer.start_status,
        "contract_type": offer.contract_type,
        "pay": view["pay"],
        "documents": files,
        "source": application.source_channel,
    }
