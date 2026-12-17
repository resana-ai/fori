"""Reports (counts only), the dashboard summary, saved views, exports and usage."""

from datetime import date, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, or_, select

from fori_api import clock
from fori_api.access import Access, access
from fori_api.deps import PlatformDep, TenantDB
from fori_api.errors import Problem
from fori_api.idempotency import IdempotentRoute
from fori_api.ids import new_id
from fori_api.models.hiring import Requisition
from fori_api.models.org import Branch
from fori_api.models.work import ExportJob, SavedView, UsageRecord
from fori_api.ratelimit import check
from fori_api.schemas.common import PlausibleDate
from fori_api.services import analytics, staffing
from fori_api.services.common import get, jalali_month
from fori_api.services.events import audit

router = APIRouter(tags=["reports"], route_class=IdempotentRoute)

Viewer = Annotated[Access, Depends(access("fori.reports:read", "viewer"))]
HQReports = Annotated[Access, Depends(access("fori.reports:read", "recruiter"))]
Lead = Annotated[Access, Depends(access("fori.reports:read", "shift_lead"))]
Exporter = Annotated[Access, Depends(access("fori.exports:read", "recruiter"))]
Admin = Annotated[Access, Depends(access("fori.settings:read", "admin"))]


class In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class SavedViewIn(In):
    name: str = Field(min_length=1, max_length=120)
    scope: Literal["private", "org"] = "private"
    resource: Literal["applications", "reports"]
    filters: dict[str, Any] = Field(default_factory=dict)
    columns: list[str] = Field(default_factory=list, max_length=30)


class ExportIn(In):
    kind: Literal["applications", "hires", "attendance", "funnel"]
    format: Literal["csv", "xlsx"] = "csv"
    filters: dict[str, Any] = Field(default_factory=dict)


async def _scope(
    session: Any,
    who: Access,
    branch_id: str | None,
    region_id: str | None,
    requisition_id: str | None,
    from_date: date | None,
    to_date: date | None,
) -> analytics.Scope:
    allowed = who.branches("viewer" if who.is_viewer and who.level() <= 1 else "branch_manager")
    branches: frozenset[str] | None = allowed
    if region_id:
        in_region = frozenset(
            (await session.scalars(select(Branch.id).where(Branch.region_id == region_id))).all()
        )
        branches = in_region if branches is None else branches & in_region
    if branch_id:
        if branches is not None and branch_id not in branches:
            raise Problem(403, "branch-scope-denied", "Outside your branches")
        branches = frozenset({branch_id})
    if from_date and to_date and (to_date - from_date).days > 366:
        raise Problem(422, "validation-error", "Invalid input", "at most one year")
    return analytics.Scope.build(
        branch_ids=branches, requisition_id=requisition_id, from_date=from_date, to_date=to_date
    )


async def _report_limit(request: Request, response: Response, who: Access) -> None:
    await check(request, response, "reports", who.tenant_id)


@router.get("/reports/funnel", summary="Funnel per branch, region, requisition or channel")
async def funnel(
    request: Request,
    response: Response,
    session: TenantDB,
    who: Viewer,
    branch_id: str | None = None,
    region_id: str | None = None,
    requisition_id: str | None = None,
    from_date: Annotated[PlausibleDate | None, Query(alias="from")] = None,
    to_date: Annotated[PlausibleDate | None, Query(alias="to")] = None,
    group_by: Annotated[str, Query(pattern="^(none|day|week|channel)$")] = "none",
) -> dict[str, Any]:
    await _report_limit(request, response, who)
    scope = await _scope(session, who, branch_id, region_id, requisition_id, from_date, to_date)
    return await analytics.ANALYTICS.funnel(session, scope, group_by)


@router.get("/reports/no-show", summary="Attendance by branch, weekday, slot hour and channel")
async def no_show_report(
    request: Request,
    response: Response,
    session: TenantDB,
    who: Viewer,
    branch_id: str | None = None,
    region_id: str | None = None,
    from_date: Annotated[PlausibleDate | None, Query(alias="from")] = None,
    to_date: Annotated[PlausibleDate | None, Query(alias="to")] = None,
) -> dict[str, Any]:
    await _report_limit(request, response, who)
    scope = await _scope(session, who, branch_id, region_id, None, from_date, to_date)
    return await analytics.ANALYTICS.no_show(session, scope)


@router.get("/reports/channels", summary="Applies, hires and cost per hire by channel and code")
async def channels(
    request: Request,
    response: Response,
    session: TenantDB,
    who: Viewer,
    branch_id: str | None = None,
    requisition_id: str | None = None,
) -> dict[str, Any]:
    await _report_limit(request, response, who)
    scope = await _scope(session, who, branch_id, None, requisition_id, None, None)
    return await analytics.ANALYTICS.channels(session, scope)


@router.get("/reports/cost-per-hire", summary="Declared cost per hire by channel")
async def cost_per_hire(
    request: Request,
    response: Response,
    session: TenantDB,
    who: Viewer,
    requisition_id: str | None = None,
) -> dict[str, Any]:
    await _report_limit(request, response, who)
    scope = await _scope(session, who, None, None, requisition_id, None, None)
    return {"by_channel": (await analytics.ANALYTICS.channels(session, scope))["by_channel"]}


@router.get("/reports/rules-impact", summary="How often each rule left people out (counts only)")
async def rules_impact(
    request: Request,
    response: Response,
    session: TenantDB,
    who: HQReports,
    requisition_id: str | None = None,
    from_date: Annotated[PlausibleDate | None, Query(alias="from")] = None,
    to_date: Annotated[PlausibleDate | None, Query(alias="to")] = None,
) -> dict[str, Any]:
    await _report_limit(request, response, who)
    scope = await _scope(session, who, None, None, requisition_id, from_date, to_date)
    return await analytics.ANALYTICS.rules_impact(session, scope)


@router.get(
    "/reports/fairness",
    summary="Four-fifths rule on voluntary self-identification (groups under 30 hidden)",
)
async def fairness(
    request: Request,
    response: Response,
    session: TenantDB,
    who: HQReports,
    platform: PlatformDep,
    branch_id: str | None = None,
    requisition_id: str | None = None,
) -> dict[str, Any]:
    await _report_limit(request, response, who)
    scope = await _scope(session, who, branch_id, None, requisition_id, None, None)
    report = await analytics.ANALYTICS.fairness(session, scope)
    plan = await platform.entitlements(who.tenant_id)
    if not plan.has("rules_report"):
        flagged = any(d["flagged"] for d in report["dimensions"].values())
        return {"detail": "alert_only", "flagged": flagged, "minimum_group": 30}
    return report


@router.get("/reports/time-to-hire", summary="Median days from applying to accepting an offer")
async def time_to_hire(
    request: Request,
    response: Response,
    session: TenantDB,
    who: Viewer,
    branch_id: str | None = None,
    requisition_id: str | None = None,
    from_date: Annotated[PlausibleDate | None, Query(alias="from")] = None,
    to_date: Annotated[PlausibleDate | None, Query(alias="to")] = None,
) -> dict[str, Any]:
    await _report_limit(request, response, who)
    scope = await _scope(session, who, branch_id, None, requisition_id, from_date, to_date)
    return await analytics.ANALYTICS.time_to_hire(session, scope)


@router.get(
    "/reports/branch-health",
    summary="Shortfall, empty slots, inactive managers and overdue tasks per branch",
)
async def branch_health(
    request: Request,
    response: Response,
    session: TenantDB,
    who: Viewer,
    region_id: str | None = None,
) -> dict[str, Any]:
    await _report_limit(request, response, who)
    scope = await _scope(session, who, None, region_id, None, None, None)
    return await analytics.ANALYTICS.branch_health(session, scope)


@router.get(
    "/staffing",
    tags=["staffing"],
    summary="Seats, filled seats and people in the pipeline per branch and open requisition "
    "(counts only)",
)
async def staffing_board(
    request: Request,
    response: Response,
    session: TenantDB,
    who: Viewer,
    region_id: str | None = None,
    branch_id: str | None = None,
    requisition_id: str | None = None,
    only_short: bool = False,
) -> dict[str, Any]:
    await _report_limit(request, response, who)
    scope = await _scope(session, who, branch_id, region_id, None, None, None)
    return await staffing.board(
        session,
        branch_ids=scope.branch_ids,
        requisition_id=requisition_id,
        only_short=only_short,
    )


@router.get("/dashboard/summary", summary="Home of HQ or of a branch")
async def dashboard(session: TenantDB, who: Lead, branch_id: str | None = None) -> dict[str, Any]:
    scope = who.branches("shift_lead")
    if branch_id:
        who.require("shift_lead", branch_id)
        scope = frozenset({branch_id})
    return await analytics.dashboard(session, scope)


# --- saved views --------------------------------------------------------------------------------


def _view_out(row: SavedView) -> dict[str, Any]:
    return {
        "id": row.id,
        "name": row.name,
        "scope": row.scope,
        "resource": row.resource,
        "filters": row.filters,
        "columns": row.columns,
        "owner_id": row.owner_id,
    }


@router.get("/saved-views", tags=["saved-views"], summary="My views and the organisation's")
async def list_views(
    session: TenantDB,
    who: Viewer,
    resource: Annotated[str | None, Query(pattern="^(applications|reports)$")] = None,
) -> list[dict[str, Any]]:
    stmt = select(SavedView).where(or_(SavedView.owner_id == who.user_id, SavedView.scope == "org"))
    if resource:
        stmt = stmt.where(SavedView.resource == resource)
    return [_view_out(r) for r in (await session.scalars(stmt.order_by(SavedView.name))).all()]


@router.post("/saved-views", tags=["saved-views"], status_code=201, summary="Save a view")
async def create_view(body: SavedViewIn, session: TenantDB, who: Viewer) -> dict[str, Any]:
    if body.scope == "org" and not who.is_hq:
        raise Problem(403, "forbidden", "Only HQ shares views with the organisation")
    row = SavedView(
        id=new_id("svw"), tenant_id=who.tenant_id, owner_id=who.user_id, **body.model_dump()
    )
    session.add(row)
    await session.flush()
    return _view_out(row)


@router.delete("/saved-views/{view_id}", tags=["saved-views"], status_code=204, summary="Delete")
async def delete_view(view_id: str, session: TenantDB, who: Viewer) -> Response:
    row = await get(session, SavedView, view_id)
    if row.owner_id != who.user_id and not (row.scope == "org" and who.is_admin):
        raise Problem(403, "forbidden", "Not your view")
    await session.delete(row)
    return Response(status_code=204)


# --- exports and usage --------------------------------------------------------------------------


def _export_out(row: ExportJob) -> dict[str, Any]:
    return {
        "id": row.id,
        "kind": row.kind,
        "format": row.format,
        "contains_pii": row.contains_pii,
        "status": row.status,
        "row_count": row.row_count,
        "expires_at": row.expires_at,
        "error": row.error,
    }


@router.post(
    "/exports",
    tags=["exports"],
    status_code=202,
    summary="Build a CSV/XLSX in the background (personal data: admin only, watermarked)",
)
async def create_export(
    body: ExportIn, request: Request, response: Response, session: TenantDB, who: Exporter
) -> dict[str, Any]:
    pii = body.kind in ("applications", "hires")
    if pii and not who.is_admin:
        raise Problem(403, "forbidden", "Personal data exports are admin only")
    await check(request, response, "exports", who.tenant_id, slug="export-limit")
    row = ExportJob(
        id=new_id("exp"),
        tenant_id=who.tenant_id,
        kind=body.kind,
        filters=body.filters,
        format=body.format,
        contains_pii=pii,
        requested_by=who.user_id,
        expires_at=clock.now() + timedelta(days=7),
    )
    session.add(row)
    await session.flush()
    audit(
        session,
        who.principal,
        tenant_id=who.tenant_id,
        action="export.requested",
        target=row.id,
        details={"kind": body.kind, "pii": pii},
    )
    return _export_out(row)


@router.get("/exports/{export_id}", tags=["exports"], summary="Status and a 5-minute download link")
async def get_export(
    export_id: str, session: TenantDB, who: Exporter, platform: PlatformDep
) -> dict[str, Any]:
    row = await get(session, ExportJob, export_id)
    if row.contains_pii and not who.is_admin:
        raise Problem(403, "forbidden", "Personal data exports are admin only")
    out = _export_out(row)
    if row.status == "ready" and row.file_id:
        out["url"] = await platform.file_url(row.file_id, ttl_seconds=300, org_id=row.tenant_id)
        audit(
            session,
            who.principal,
            tenant_id=who.tenant_id,
            action="export.downloaded",
            target=row.id,
        )
    return out


@router.get("/usage", tags=["usage"], summary="This month: active branches, SMS, quota and wallet")
async def usage(session: TenantDB, who: Admin, platform: PlatformDep) -> dict[str, Any]:
    period = jalali_month()
    rows = (
        await session.execute(
            select(
                UsageRecord.metric, func.count(), func.coalesce(func.sum(UsageRecord.quantity), 0)
            )
            .where(UsageRecord.period == period)
            .group_by(UsageRecord.metric)
        )
    ).all()
    metrics = {metric: (int(count), int(total)) for metric, count, total in rows}
    plan = await platform.entitlements(who.tenant_id)
    open_count = await session.scalar(
        select(func.count()).select_from(Requisition).where(Requisition.status == "open")
    )
    included = plan.limits.get("sms_included", -1)
    used = metrics.get("sms", (0, 0))[1]
    return {
        "period": period,
        "plan": plan.plan,
        "active_branches": metrics.get("active_branch", (0, 0))[0],
        "active_branch_limit": plan.limits.get("active_branches", -1),
        "open_requisitions": int(open_count or 0),
        "open_requisition_limit": plan.limits.get("open_requisitions", -1),
        "sms": {
            "used": used,
            "included": included,
            "percent": round(100 * used / included, 1) if included > 0 else None,
            "wallet": plan.has("sms_wallet"),
        },
    }
