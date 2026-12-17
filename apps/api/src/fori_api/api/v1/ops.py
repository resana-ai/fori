"""Resana operations (``ops``): the policy queue, abuse reports and suspensions, reference data
with a two-person rule, and OTP blocks against SMS pumping. Cross-organisation by design; every
action is audited with the organisation it touched.
"""

from collections.abc import AsyncIterator
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Path, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from fori_api import clock
from fori_api.db import system_session
from fori_api.deps import PlatformDep, get_sessionmaker
from fori_api.domain.legal import DEFAULT_LEGAL
from fori_api.domain.lint import DICTIONARY_VERSION, SUGGESTIONS
from fori_api.domain.shifts import parse_time
from fori_api.domain.tokens import keyed_hash
from fori_api.errors import Problem
from fori_api.idempotency import IdempotentRoute
from fori_api.models.hiring import AbuseReport, Opening, PolicyReview, Requisition
from fori_api.models.org import HolidayCalendar, ReferenceConfig
from fori_api.platform import Platform
from fori_api.schemas.common import MAX_RIALS, PlausibleDate
from fori_api.security import CurrentPrincipal, Principal
from fori_api.services import messaging, requisitions
from fori_api.services.common import bind_tenant
from fori_api.services.events import audit
from fori_api.settings import get_settings

router = APIRouter(prefix="/ops", tags=["ops"], route_class=IdempotentRoute)


async def ops_principal(principal: CurrentPrincipal) -> Principal:
    """Resana staff only: ``fori.ops:write`` is ``staff_only`` in Fori's manifest, so Core puts
    it in a token only for its staff; agents and service tokens never pass."""
    if "fori.ops:write" not in principal.scopes:
        raise Problem(403, "insufficient-scope", "Missing scope", required_scope="fori.ops:write")
    if not principal.is_human:
        raise Problem(403, "human-action-required", "A person must do this", requires_human=True)
    return principal


async def ops_db(request: Request) -> AsyncIterator[AsyncSession]:
    async with system_session(get_sessionmaker(request)) as session:
        yield session


Ops = Annotated[Principal, Depends(ops_principal)]
OpsDB = Annotated[AsyncSession, Depends(ops_db, scope="function")]  # commits before the response
JalaliYear = Annotated[int, Path(ge=1400, le=1420)]  # as the holidays calendar serves them


class In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class PolicyDecisionIn(In):
    decision: Literal["approved", "rejected"]
    note: str = Field(min_length=3, max_length=2000)


class AbuseResolveIn(In):
    action: Literal["confirm", "dismiss"]
    suspend: bool = False
    note: str = Field("", max_length=1000)


class TermIn(In):
    category: str = Field(pattern="^(" + "|".join(SUGGESTIONS) + ")$")
    pattern: str = Field(min_length=2, max_length=80)
    severity: Literal["block", "warn"] = "block"


class LintDictionaryIn(In):
    version: str = Field(min_length=3, max_length=40)
    terms: list[TermIn] = Field(max_length=500)


class LegalConfigIn(In):
    version: str = Field(min_length=3, max_length=40)
    jalali_year: int = Field(ge=1400, le=1420)
    min_working_age: int = Field(15, ge=14, le=18)
    adult_age: int = Field(18, ge=18, le=21)
    night_start: str = Field("22:00", pattern=r"^\d{1,2}:\d{2}$")
    night_end: str = Field("06:00", pattern=r"^\d{1,2}:\d{2}$")
    weekly_hours: int = Field(44, ge=30, le=60)
    min_wage: dict[Literal["hourly", "daily", "monthly"], Annotated[int, Field(ge=0, le=MAX_RIALS)]]

    @field_validator("night_start", "night_end")
    @classmethod
    def _clock(cls, value: str) -> str:
        t = parse_time(value)  # every slot and shift is checked against these once approved
        return f"{t.hour:02d}:{t.minute:02d}"


class HolidayIn(In):
    date: PlausibleDate
    name: str = Field(min_length=2, max_length=120)


class HolidaysIn(In):
    version: str = Field(min_length=3, max_length=40)
    days: list[HolidayIn] = Field(max_length=60)


class OtpBlocksIn(In):
    prefixes: list[str] = Field(default_factory=list, max_length=200)
    ips: list[str] = Field(default_factory=list, max_length=500)
    replace: bool = False


async def _two_person(
    session: AsyncSession, principal: Principal, key: str, version: str, value: dict[str, Any]
) -> dict[str, Any]:
    """The first ops person proposes; a different second person submitting the same value
    activates it."""
    proposal = await session.get(ReferenceConfig, f"{key}:proposal", with_for_update=True)
    if proposal is None or proposal.value != value or proposal.version != version:
        if proposal is None:
            proposal = ReferenceConfig(key=f"{key}:proposal", version=version, value=value)
            session.add(proposal)
        proposal.version = version
        proposal.value = value
        proposal.approved_by = [principal.sub]
        proposal.updated_at = clock.now()
        audit(session, principal, tenant_id=None, action=f"ops.{key}_proposed", target=key)
        return {
            "status": "pending_second_approval",
            "version": version,
            "approved_by": [principal.sub],
        }
    if principal.sub in proposal.approved_by:
        raise Problem(409, "two-person-rule", "A second person must approve")
    approvers = [*proposal.approved_by, principal.sub]
    active = await session.get(ReferenceConfig, key, with_for_update=True)
    if active is None:
        active = ReferenceConfig(key=key, version=version, value=value)
        session.add(active)
    active.version = version
    active.value = value
    active.approved_by = approvers
    active.updated_at = clock.now()
    await session.delete(proposal)
    audit(session, principal, tenant_id=None, action=f"ops.{key}_approved", target=key)
    return {"status": "active", "version": version, "approved_by": approvers}


@router.get("/policy-reviews", summary="Queue of conditions claimed to be legally required")
async def policy_reviews(session: OpsDB, who: Ops, status: str = "pending") -> list[dict[str, Any]]:
    rows = (
        await session.scalars(
            select(PolicyReview)
            .where(PolicyReview.status == status)
            .order_by(PolicyReview.created_at)
        )
    ).all()
    return [
        {
            "id": r.id,
            "tenant_id": r.tenant_id,
            "requisition_id": r.requisition_id,
            "condition": r.condition,
            "legal_basis": r.legal_basis,
            "status": r.status,
            "requested_by": r.requested_by,
            "created_at": r.created_at,
        }
        for r in rows
    ]


@router.post("/policy-reviews/{review_id}/decision", summary="Decide a policy review")
async def decide_policy(
    review_id: str, body: PolicyDecisionIn, session: OpsDB, who: Ops
) -> dict[str, Any]:
    row = await session.get(PolicyReview, review_id, with_for_update=True)
    if row is None:
        raise Problem(404, "not-found", "Not found")
    if row.status != "pending":
        raise Problem(409, "invalid-transition", "Already decided")
    row.status = body.decision
    row.reviewer_id = who.sub
    row.decided_at = clock.now()
    row.note = body.note
    audit(session, who, tenant_id=row.tenant_id, action="ops.policy_review_decided", target=row.id)
    return {"id": row.id, "status": row.status}


@router.get("/abuse-reports", summary="Reports of suspicious ads")
async def abuse_reports(session: OpsDB, who: Ops, status: str = "open") -> list[dict[str, Any]]:
    rows = (
        await session.scalars(
            select(AbuseReport).where(AbuseReport.status == status).order_by(AbuseReport.created_at)
        )
    ).all()
    return [
        {
            "id": r.id,
            "tenant_id": r.tenant_id,
            "opening_id": r.opening_id,
            "reason": r.reason,
            "details": r.details,
            "status": r.status,
            "created_at": r.created_at,
        }
        for r in rows
    ]


async def _suspend(
    session: AsyncSession, platform: Platform, opening_id: str, who: Principal, on: bool
) -> Opening:
    opening = await session.get(Opening, opening_id, with_for_update=True)
    if opening is None:
        raise Problem(404, "not-found", "Not found")
    await bind_tenant(session, opening.tenant_id)
    requisition = await session.get(Requisition, opening.requisition_id)
    opening.suspended = on
    opening.version += 1
    if on and requisition is not None and opening.status in ("open", "paused"):
        await requisitions.close_opening(
            session, platform, requisition=requisition, opening=opening, reason="closed"
        )
    audit(
        session,
        who,
        tenant_id=opening.tenant_id,
        action="ops.opening_suspended" if on else "ops.opening_unsuspended",
        target=opening.id,
    )
    admins = [
        m.user_id
        for m in await platform.org_members(opening.tenant_id)
        if m.role in ("owner", "admin")
    ]
    await messaging.notify_staff(
        platform,
        tenant_id=opening.tenant_id,
        user_ids=admins,
        template="opening_suspended" if on else "opening_unsuspended",
        data={"opening_id": opening.id},
        channels=("email", "in_app"),
    )
    return opening


@router.post(
    "/abuse-reports/{report_id}/resolve", summary="Confirm (optionally suspend) or dismiss"
)
async def resolve_abuse(
    report_id: str, body: AbuseResolveIn, session: OpsDB, who: Ops, platform: PlatformDep
) -> dict[str, Any]:
    row = await session.get(AbuseReport, report_id, with_for_update=True)
    if row is None:
        raise Problem(404, "not-found", "Not found")
    row.status = "confirmed" if body.action == "confirm" else "dismissed"
    row.resolved_by = who.sub
    row.action = "suspended" if body.action == "confirm" and body.suspend else None
    row.data = {**row.data, "note": body.note}
    if row.action == "suspended":
        await _suspend(session, platform, row.opening_id, who, True)
    return {"id": row.id, "status": row.status, "action": row.action}


@router.post("/openings/{opening_id}/suspend", summary="Suspend an ad in every channel at once")
async def suspend(
    opening_id: str, session: OpsDB, who: Ops, platform: PlatformDep
) -> dict[str, Any]:
    opening = await _suspend(session, platform, opening_id, who, True)
    return {"opening_id": opening.id, "suspended": opening.suspended, "status": opening.status}


@router.post("/openings/{opening_id}/unsuspend", summary="Lift a suspension")
async def unsuspend(
    opening_id: str, session: OpsDB, who: Ops, platform: PlatformDep
) -> dict[str, Any]:
    opening = await _suspend(session, platform, opening_id, who, False)
    return {"opening_id": opening.id, "suspended": opening.suspended, "status": opening.status}


@router.get("/lint-dictionary", summary="Active dictionary version and approved additions")
async def get_lint_dictionary(session: OpsDB, who: Ops) -> dict[str, Any]:
    row = await session.get(ReferenceConfig, "lint_dictionary")
    proposal = await session.get(ReferenceConfig, "lint_dictionary:proposal")
    return {
        "base_version": DICTIONARY_VERSION,
        "active": {
            "version": row.version,
            "terms": row.value.get("terms", []),
            "approved_by": row.approved_by,
        }
        if row
        else None,
        "proposal": {"version": proposal.version, "by": proposal.approved_by} if proposal else None,
    }


@router.put("/lint-dictionary", summary="Propose or approve dictionary additions (two people)")
async def put_lint_dictionary(body: LintDictionaryIn, session: OpsDB, who: Ops) -> dict[str, Any]:
    return await _two_person(
        session,
        who,
        "lint_dictionary",
        body.version,
        {"terms": [t.model_dump() for t in body.terms]},
    )


@router.get("/legal-config", summary="Legal configuration in force")
async def get_legal(session: OpsDB, who: Ops) -> dict[str, Any]:
    row = await session.get(ReferenceConfig, "legal")
    if row is None:
        return {
            "version": DEFAULT_LEGAL.version,
            "jalali_year": DEFAULT_LEGAL.jalali_year,
            "min_wage": DEFAULT_LEGAL.min_wage,
            "approved_by": [],
        }
    return {"version": row.version, **row.value, "approved_by": row.approved_by}


@router.put("/legal-config", summary="Propose or approve the legal configuration (two people)")
async def put_legal(body: LegalConfigIn, session: OpsDB, who: Ops) -> dict[str, Any]:
    value = body.model_dump(exclude={"version"})
    return await _two_person(session, who, "legal", body.version, value)


@router.get("/holidays/{year}", summary="Official holidays override of a Jalali year")
async def get_holidays(year: JalaliYear, session: OpsDB, who: Ops) -> dict[str, Any]:
    row = await session.get(HolidayCalendar, year)
    return (
        {"year": year, "version": row.version, "days": row.days}
        if row
        else {"year": year, "days": None}
    )


@router.put("/holidays/{year}", summary="Propose or approve a year's holidays (two people)")
async def put_holidays(
    year: JalaliYear, body: HolidaysIn, session: OpsDB, who: Ops
) -> dict[str, Any]:
    days = [d.model_dump(mode="json") for d in body.days]
    result = await _two_person(session, who, f"holidays:{year}", body.version, {"days": days})
    if result["status"] == "active":
        row = await session.get(HolidayCalendar, year)
        if row is None:
            row = HolidayCalendar(jalali_year=year, version=body.version, days=days)
            session.add(row)
        row.version = body.version
        row.days = days
        row.approved_by = result["approved_by"]
        row.updated_at = clock.now()
    return result


@router.post("/otp-blocks", summary="Block number prefixes or IPs during an SMS-pumping attack")
async def otp_blocks(body: OtpBlocksIn, session: OpsDB, who: Ops) -> dict[str, Any]:
    row = await session.get(ReferenceConfig, "otp_blocks", with_for_update=True)
    if row is None:
        row = ReferenceConfig(
            key="otp_blocks", version="1", value={"prefixes": [], "ip_hashes": []}
        )
        session.add(row)
    secret = get_settings().secret_bytes
    hashes = [keyed_hash(secret, f"ip:{ip}")[:32] for ip in body.ips]
    current = {"prefixes": [], "ip_hashes": []} if body.replace else dict(row.value)
    row.value = {
        "prefixes": sorted(set(current.get("prefixes", [])) | set(body.prefixes)),
        "ip_hashes": sorted(set(current.get("ip_hashes", [])) | set(hashes)),
    }
    row.version = str(int(row.version) + 1) if row.version.isdigit() else "1"
    row.approved_by = [who.sub]
    row.updated_at = clock.now()
    audit(session, who, tenant_id=None, action="ops.otp_blocks_changed", target="otp_blocks")
    return {
        "prefixes": len(row.value["prefixes"]),
        "ips": len(row.value["ip_hashes"]),
        "version": row.version,
    }
