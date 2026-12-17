"""Referral invitations (Moaref or HQ): a personal apply link with ``source=referral``."""

from datetime import timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from fori_api import clock
from fori_api.access import Access, access
from fori_api.deps import PlatformDep, TenantDB
from fori_api.domain.text import render
from fori_api.errors import Problem, problem_responses
from fori_api.idempotency import IdempotentRoute
from fori_api.ids import new_id
from fori_api.models.candidates import ReferralInvite
from fori_api.models.hiring import Opening, Publication, Requisition
from fori_api.models.org import Branch
from fori_api.platform.models import Notification, Recipient
from fori_api.services import apply, distribution, messaging
from fori_api.services.common import get, phone_keys

router = APIRouter(tags=["referrals"], route_class=IdempotentRoute)

Referrer = Annotated[Access, Depends(access("fori.referrals:write", "recruiter", service=True))]


class ReferralIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    requisition_id: str
    branch_id: str | None = None
    referral_ref: str = Field(min_length=3, max_length=64, description="The referrer system's id")
    phone: str | None = Field(None, description="When given, Fori texts the personal link")
    expires_days: int = Field(14, ge=1, le=60)


def _out(row: ReferralInvite) -> dict[str, Any]:
    return {
        "id": row.id,
        "requisition_id": row.requisition_id,
        "branch_id": row.branch_id,
        "referral_ref": row.referral_ref,
        "status": row.status if row.expires_at > clock.now() or row.status != "sent" else "expired",
        "application_id": row.application_id,
        "tracking_code": row.tracking_code,
        "link": distribution.short_link(row.tracking_code),
        "expires_at": row.expires_at,
    }


@router.post(
    "/referrals",
    status_code=201,
    summary="Invite a referred person to apply",
    responses=problem_responses(410),
)
async def create_referral(
    body: ReferralIn, session: TenantDB, who: Referrer, platform: PlatformDep
) -> dict[str, Any]:
    requisition = await get(session, Requisition, body.requisition_id)
    if requisition.status != "open":
        raise Problem(410, "opening-closed", "This opening is closed")
    if body.branch_id:
        opening = await session.scalar(
            select(Opening).where(
                Opening.requisition_id == requisition.id,
                Opening.branch_id == body.branch_id,
                Opening.status == "open",
            )
        )
        if opening is None:
            raise Problem(410, "opening-closed", "No open ad for that branch")
    same_ref = select(ReferralInvite).where(ReferralInvite.referral_ref == body.referral_ref)
    existing = await session.scalar(same_ref)
    if existing is not None:
        return _out(existing)
    code = distribution.tracking_code()
    while await session.scalar(select(Publication.id).where(Publication.tracking_code == code)):
        code = distribution.tracking_code()
    phone_hash = None
    e164 = None
    if body.phone:
        e164 = apply.parse_phone(body.phone)
        phone_hash = phone_keys(who.tenant_id, e164)[0]
    row = ReferralInvite(
        id=new_id("rfi"),
        tenant_id=who.tenant_id,
        requisition_id=requisition.id,
        branch_id=body.branch_id,
        referral_ref=body.referral_ref,
        phone_hash=phone_hash,
        tracking_code=code,
        expires_at=clock.now() + timedelta(days=body.expires_days),
    )
    try:
        async with session.begin_nested():
            session.add(row)
            await session.flush()
    except IntegrityError:
        # the reference is unique across organisations: a request with it that is still saving,
        # or another organisation's invitation, holds it
        existing = await session.scalar(same_ref)
        if existing is None:
            raise Problem(409, "conflict", "This referral_ref is already in use") from None
        return _out(existing)
    if e164:
        branch = await session.get(Branch, body.branch_id) if body.branch_id else None
        text = render(
            "apply_link",
            {
                "sender": await messaging.sender_name(session, platform, who.tenant_id),
                "title": requisition.title,
                "branch": branch.name if branch else "شعبه‌ها",
                "apply_url": distribution.short_link(code),
            },
        )
        await platform.notify(
            Notification(
                recipient=Recipient(phone=e164),
                template="fori.apply_link",
                data={"text": text},
                channels=["sms"],
                org_id=who.tenant_id,
                idempotency_key=f"{row.id}:invite",
            )
        )
        await messaging.record_sms(session, who.tenant_id)
    return _out(row)


@router.get("/referrals/{referral_id}", summary="Invitation status: sent, applied or expired")
async def get_referral(referral_id: str, session: TenantDB, who: Referrer) -> dict[str, Any]:
    return _out(await get(session, ReferralInvite, referral_id))
