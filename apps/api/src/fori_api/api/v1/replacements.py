"""Replacement search: a seat that is free again, who could take it, asking them, and the offer."""

from datetime import date, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field

from fori_api.access import Access, access
from fori_api.deps import TenantDB
from fori_api.idempotency import IdempotentRoute
from fori_api.models.decisions import Replacement
from fori_api.models.hiring import Opening
from fori_api.schemas.common import PlausibleDate
from fori_api.services import replacements
from fori_api.services.common import get

router = APIRouter(tags=["replacements"], route_class=IdempotentRoute)

Manager = Annotated[Access, Depends(access("fori.offers:write", "branch_manager"))]
HumanManager = Annotated[Access, Depends(access("fori.offers:write", "branch_manager", human=True))]
Status = Literal["open", "filled", "closed"]


class In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class StartIn(In):
    opening_id: str = Field(min_length=3, max_length=40)
    shift_key: str = Field(min_length=1, max_length=32)
    start_date: PlausibleDate


class AskIn(In):
    application_ids: list[str] = Field(min_length=1, max_length=replacements.MAX_ASKED)
    expected_count: int = Field(ge=1, le=replacements.MAX_ASKED)


class BranchRef(BaseModel):
    id: str
    name: str


class ReplacementItem(BaseModel):
    id: str
    opening_id: str
    requisition_id: str
    role_title: str
    branch: BranchRef
    reason: Literal["declined", "expired", "no_start", "manual"]
    shift_key: str
    shift_label: str
    start_date: date
    status: Status
    asked: int
    said_no: int
    taken_by: str | None = Field(description="The application of the person who said yes")
    new_offer_id: str | None
    created_at: datetime
    version: int


class PersonOut(BaseModel):
    first_name: str
    phone_last4: str


class Facts(BaseModel):
    """Everything the order of the list is made of, as the manager sees it."""

    shift_suits: bool
    interviewed: bool
    chose_branch: bool
    distance_km: float | None = Field(description="From the nearest branch the person chose")
    free_from: date | None
    free_in_time: bool
    applied_at: datetime


class CandidateOut(BaseModel):
    application_id: str
    applicant: PersonOut
    application_status: str
    facts: Facts


class InviteOut(CandidateOut):
    state: Literal["open", "yes", "no", "taken", "closed", "late"]
    expires_at: datetime
    answered_at: datetime | None


class ReplacementDetail(ReplacementItem):
    answer_hours: int
    max_asked_at_once: int
    invites: list[InviteOut]
    candidates: list[CandidateOut]


class DraftedOut(BaseModel):
    offer_id: str
    status: str


async def _row(session: TenantDB, who: Access, row_id: str, *, lock: bool = False) -> Replacement:
    row = await get(session, Replacement, row_id, lock=lock)
    who.require("branch_manager", row.branch_id)
    return row


async def _detail(session: TenantDB, who: Access, row: Replacement) -> ReplacementDetail:
    await session.flush()
    return ReplacementDetail.model_validate(await replacements.detail(session, who, row))


@router.get("/replacements", summary="Seats that need another person, soonest start first")
async def list_replacements(
    who: Manager, session: TenantDB, status: Annotated[Status | None, Query()] = None
) -> list[ReplacementItem]:
    rows: list[dict[str, Any]] = await replacements.listed(session, who, status=status)
    return [ReplacementItem.model_validate(r) for r in rows]


@router.post("/replacements", summary="Look for a person for a missing seat", status_code=201)
async def start_replacement(body: StartIn, who: Manager, session: TenantDB) -> ReplacementDetail:
    opening = await get(session, Opening, body.opening_id)
    row = await replacements.start(
        session, who, opening=opening, shift_key=body.shift_key, start_date=body.start_date
    )
    return await _detail(session, who, row)


@router.get("/replacements/{replacement_id}", summary="Who was asked and who can be asked")
async def get_replacement(
    replacement_id: str, who: Manager, session: TenantDB
) -> ReplacementDetail:
    return await _detail(session, who, await _row(session, who, replacement_id))


@router.post("/replacements/{replacement_id}/ask", summary="Ask the people picked (people only)")
async def ask_replacement(
    replacement_id: str, body: AskIn, who: HumanManager, session: TenantDB
) -> ReplacementDetail:
    row = await _row(session, who, replacement_id, lock=True)
    await replacements.ask(
        session,
        who,
        row,
        application_ids=body.application_ids,
        expected_count=body.expected_count,
    )
    return await _detail(session, who, row)


@router.post(
    "/replacements/{replacement_id}/offer",
    summary="Draft the offer of the person who said yes",
    status_code=201,
)
async def draft_replacement_offer(
    replacement_id: str, who: Manager, session: TenantDB
) -> DraftedOut:
    row = await _row(session, who, replacement_id, lock=True)
    offer = await replacements.prepare_offer(session, who, row)
    return DraftedOut(offer_id=offer.id, status=offer.status)


@router.post("/replacements/{replacement_id}/close", summary="Stop looking")
async def close_replacement(
    replacement_id: str, who: Manager, session: TenantDB
) -> ReplacementDetail:
    row = await _row(session, who, replacement_id, lock=True)
    await replacements.close(session, who, row)
    return await _detail(session, who, row)


@router.post("/replacements/{replacement_id}/reopen", summary="Look again")
async def reopen_replacement(
    replacement_id: str, who: Manager, session: TenantDB
) -> ReplacementDetail:
    row = await _row(session, who, replacement_id, lock=True)
    await replacements.reopen(session, who, row)
    return await _detail(session, who, row)
