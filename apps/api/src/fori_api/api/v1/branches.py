"""Branches, regions, shift and capacity templates, closures, staff, import, posters, holidays."""

from datetime import date, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Header, Query, Response, UploadFile
from fastapi.responses import JSONResponse, PlainTextResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from fori_api import clock
from fori_api.access import Access, access
from fori_api.concurrency import check_if_match, set_etag
from fori_api.deps import PlatformDep, TenantDB
from fori_api.domain import calendar as calendar_domain
from fori_api.domain import csvimport
from fori_api.domain.display import TEHRAN
from fori_api.domain.shifts import overlaps_night, parse_time
from fori_api.domain.tokens import new_token
from fori_api.errors import Problem, problem_responses
from fori_api.idempotency import IdempotentRoute
from fori_api.ids import new_id
from fori_api.models.hiring import Opening
from fori_api.models.org import (
    Branch,
    BranchClosure,
    BranchImport,
    CapacityTemplate,
    Region,
    ShiftTemplate,
    StaffAssignment,
)
from fori_api.models.scheduling import Booking, Slot
from fori_api.pagination import Cursor, Limit, Page, paginate, total_of
from fori_api.schemas.org import (
    BranchIn,
    BranchOut,
    BranchPatch,
    CapacityTemplatesIn,
    CapacityTemplatesOut,
    ClosureIn,
    ClosureOut,
    Geo,
    HolidayOut,
    HolidaysOut,
    ImportOut,
    ImportRowOut,
    RegionIn,
    RegionOut,
    RegionPatch,
    ShiftTemplateOut,
    ShiftTemplatesIn,
    StaffIn,
    StaffOut,
    capacity_out,
    shift_out,
)
from fori_api.services import config, posters, scheduling, tombstones
from fori_api.services.common import get
from fori_api.services.events import audit
from fori_api.services.search import matches_key
from fori_api.settings import get_settings

router = APIRouter(tags=["branches"], route_class=IdempotentRoute)

Read = Annotated[Access, Depends(access("fori.branches:read", "shift_lead"))]
Viewer = Annotated[Access, Depends(access("fori.branches:read", "viewer"))]
RegionWrite = Annotated[Access, Depends(access("fori.branches:write", "region_manager"))]
BranchManage = Annotated[Access, Depends(access("fori.branches:write", "branch_manager"))]
HQ = Annotated[Access, Depends(access("fori.branches:write", "recruiter"))]
HQRead = Annotated[Access, Depends(access("fori.branches:read", "recruiter"))]
Admin = Annotated[Access, Depends(access("fori.branches:write", "admin"))]
IfMatch = Annotated[str | None, Header(description="ETag of the copy you edited")]
ETAG_ERRORS = problem_responses(412, 428)
# rebuilding slots counts the branch as active this month, which the plan may not allow
PLAN_ETAG_ERRORS = problem_responses(402, 412, 428)
MAX_IMPORT_BYTES = 5 * 1024 * 1024


async def _staff(session: AsyncSession, branch_ids: list[str]) -> dict[str, dict[str, list[str]]]:
    rows = (
        await session.execute(
            select(StaffAssignment.scope_id, StaffAssignment.role, StaffAssignment.user_id).where(
                StaffAssignment.scope_kind == "branch", StaffAssignment.scope_id.in_(branch_ids)
            )
        )
    ).all()
    staff: dict[str, dict[str, list[str]]] = {
        b: {"manager": [], "shift_lead": []} for b in branch_ids
    }
    for scope_id, role, user_id in rows:
        staff[scope_id][role].append(user_id)
    return staff


def _out(branch: Branch, staff: dict[str, list[str]] | None = None) -> BranchOut:
    staff = staff or {"manager": [], "shift_lead": []}
    return BranchOut(
        id=branch.id,
        code=branch.code,
        public_code=branch.public_code,
        name=branch.name,
        region_id=branch.region_id,
        city=branch.city,
        district=branch.district,
        address_text=branch.address_text,
        geo=Geo(**branch.geo) if branch.geo else None,
        map_url=branch.map_url,
        phone=branch.phone,
        status=branch.status,
        code_locked=branch.code_locked,
        interviews_on_holidays=branch.interviews_on_holidays,
        managers=sorted(staff["manager"]),
        shift_leads=sorted(staff["shift_lead"]),
        version=branch.version,
        created_at=branch.created_at,
    )


async def branch_out(session: AsyncSession, branch: Branch) -> BranchOut:
    return _out(branch, (await _staff(session, [branch.id]))[branch.id])


def public_code(code: str) -> str:
    return f"{code.lower()}-{new_token(4).lower()}"


async def _region_check(session: AsyncSession, region_id: str | None) -> None:
    if region_id is not None:
        await get(session, Region, region_id)


async def _code_free(session: AsyncSession, code: str, exclude: str | None = None) -> None:
    stmt = select(Branch.id).where(func.upper(Branch.code) == code.upper())
    if exclude:
        stmt = stmt.where(Branch.id != exclude)
    if await session.scalar(stmt):
        raise Problem(409, "conflict", "Branch code already used", code=code)


@router.get("/branches", summary="Branches in your scope (HQ sees all)")
async def list_branches(
    session: TenantDB,
    who: Read,
    region_id: str | None = None,
    status: Annotated[str | None, Query(pattern="^(active|archived)$")] = None,
    q: Annotated[str | None, Query(max_length=80, description="Name, code or district")] = None,
    limit: Limit = 20,
    cursor: Cursor = None,
) -> Page[BranchOut]:
    stmt = select(Branch)
    scope = who.branches("shift_lead")
    if scope is not None:
        stmt = stmt.where(Branch.id.in_(scope))
    if region_id:
        stmt = stmt.where(Branch.region_id == region_id)
    if status:
        stmt = stmt.where(Branch.status == status)
    if q:
        stmt = stmt.where(matches_key(q, Branch.search_text.expression))
    total = await total_of(session, stmt)
    rows, next_cursor = await paginate(
        session, stmt, created_at=Branch.created_at, id_=Branch.id, limit=limit, cursor=cursor
    )
    staff = await _staff(session, [b.id for b in rows])
    return Page(items=[_out(b, staff[b.id]) for b in rows], next_cursor=next_cursor, total=total)


@router.post("/branches", status_code=201, summary="Create a branch")
async def create_branch(
    body: BranchIn, session: TenantDB, who: HQ, response: Response
) -> BranchOut:
    await _code_free(session, body.code)
    await _region_check(session, body.region_id)
    branch = Branch(
        id=new_id("br"),
        tenant_id=who.tenant_id,
        code=body.code.upper(),
        public_code=public_code(body.code),
        name=body.name,
        region_id=body.region_id,
        city=body.city,
        district=body.district,
        address_text=body.address_text,
        geo=body.geo.model_dump() if body.geo else None,
        map_url=body.map_url or (f"geo:{body.geo.lat},{body.geo.lng}" if body.geo else None),
        phone=body.phone,
    )
    session.add(branch)
    await session.flush()
    audit(
        session, who.principal, tenant_id=who.tenant_id, action="branch.created", target=branch.id
    )
    set_etag(response, branch.version)
    response.headers["Location"] = f"/v1/branches/{branch.id}"
    return await branch_out(session, branch)


@router.get(
    "/branches/import-template",
    summary="CSV template for the branch import",
    response_class=Response,  # the file itself, so only its CSV is documented
    responses={200: {"content": {"text/csv": {"schema": {"type": "string"}}}}},
)
async def import_template(who: HQ) -> PlainTextResponse:
    return PlainTextResponse(
        csvimport.TEMPLATE_CSV,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="fori-branches.csv"'},
    )


def _import_out(row: BranchImport) -> ImportOut:
    items = [ImportRowOut(**r) for r in row.rows]
    ok = sum(1 for r in items if r.ok)
    return ImportOut(
        id=row.id,
        filename=row.filename,
        status=row.status,
        rows=items,
        ok_count=ok,
        error_count=len(items) - ok,
        committed_count=row.committed_count,
    )


@router.post(
    "/branches/import",
    status_code=201,
    summary="Upload CSV/XLSX: preview with an error per row (nothing is saved yet)",
)
async def import_branches(
    session: TenantDB, who: HQ, file: Annotated[UploadFile, File(description="CSV or XLSX")]
) -> ImportOut:
    content = await file.read(MAX_IMPORT_BYTES + 1)
    if len(content) > MAX_IMPORT_BYTES:
        raise Problem(422, "validation-error", "Invalid input", "File larger than 5 MB")
    existing = set((await session.scalars(select(Branch.code))).all())
    name = (file.filename or "branches.csv")[:200]
    try:
        parsed = (
            csvimport.parse_xlsx(content, existing)
            if name.lower().endswith(".xlsx")
            else csvimport.parse_csv(content, existing)
        )
    except Exception as exc:  # a broken spreadsheet is the user's input, not a server error
        raise Problem(422, "validation-error", "Invalid input", "Unreadable file") from exc
    row = BranchImport(
        id=new_id("imp"),
        tenant_id=who.tenant_id,
        filename=name,
        rows=[{"row": r.row, "data": r.data, "errors": r.errors, "ok": r.ok} for r in parsed],
        created_by=who.user_id,
    )
    session.add(row)
    await session.flush()
    return _import_out(row)


@router.get("/branches/import/{import_id}", summary="Row-by-row preview of an import")
async def get_import(import_id: str, session: TenantDB, who: HQ) -> ImportOut:
    return _import_out(await get(session, BranchImport, import_id))


@router.post(
    "/branches/import/{import_id}/commit",
    summary="Save only the healthy rows (an existing code updates that branch)",
)
async def commit_import(import_id: str, session: TenantDB, who: HQ) -> ImportOut:
    row = await get(session, BranchImport, import_id, lock=True)
    if row.status == "committed":
        return _import_out(row)
    regions = {r.name: r for r in (await session.scalars(select(Region))).all()}
    count = 0
    for item in row.rows:
        if not item["ok"]:
            continue
        data = item["data"]
        region_id = None
        if data.get("region"):
            region = regions.get(data["region"])
            if region is None:
                region = Region(id=new_id("rgn"), tenant_id=who.tenant_id, name=data["region"])
                session.add(region)
                regions[region.name] = region
            region_id = region.id
        branch = await session.scalar(
            select(Branch).where(Branch.code == data["code"]).with_for_update()
        )
        if branch is None:
            branch = Branch(
                id=new_id("br"),
                tenant_id=who.tenant_id,
                code=data["code"],
                public_code=public_code(data["code"]),
                name=data["name"],
                address_text=data["address"],
            )
            session.add(branch)
        else:
            branch.version += 1
        branch.name = data["name"]
        branch.address_text = data["address"]
        branch.region_id = region_id or branch.region_id
        branch.city = data.get("city")
        branch.district = data.get("district")
        branch.geo = data.get("geo")
        branch.map_url = data.get("map_url")
        branch.phone = data.get("phone")
        await session.flush()
        if data.get("shifts"):
            await _replace_shifts(
                session,
                branch,
                [
                    {
                        "key": f"s{i + 1}",
                        "name": s["name"],
                        "weekdays": [0, 1, 2, 3, 4, 5, 6],
                        "start": s["start"],
                        "end": s["end"],
                    }
                    for i, s in enumerate(data["shifts"])
                ],
            )
        count += 1
    row.status = "committed"
    row.committed_count = count
    audit(
        session,
        who.principal,
        tenant_id=who.tenant_id,
        action="branches.imported",
        target=row.id,
        details={"count": count},
    )
    return _import_out(row)


@router.get("/branches/{branch_id}", summary="One branch")
async def get_branch(branch_id: str, session: TenantDB, who: Read, response: Response) -> BranchOut:
    who.require("shift_lead", branch_id)
    branch = await get(session, Branch, branch_id)
    set_etag(response, branch.version)
    return await branch_out(session, branch)


@router.patch("/branches/{branch_id}", summary="Edit a branch (If-Match)", responses=ETAG_ERRORS)
async def update_branch(
    branch_id: str,
    body: BranchPatch,
    session: TenantDB,
    who: RegionWrite,
    response: Response,
    if_match: IfMatch = None,
) -> BranchOut:
    who.require("region_manager", branch_id)
    branch = await get(session, Branch, branch_id, lock=True)
    check_if_match(if_match, branch.version)
    changes = body.model_dump(exclude_unset=True)
    if "code" in changes and changes["code"] and changes["code"].upper() != branch.code:
        if branch.code_locked:
            raise Problem(409, "code-locked", "Branch code is locked after the first poster")
        await _code_free(session, changes["code"], exclude=branch.id)
        changes["code"] = changes["code"].upper()
    if "region_id" in changes:
        if not who.is_hq:
            raise Problem(403, "forbidden", "Only HQ moves branches between regions")
        await _region_check(session, changes["region_id"])
    if "geo" in changes:
        changes["geo"] = body.geo.model_dump() if body.geo else None
    for key, value in changes.items():
        setattr(branch, key, value)
    branch.version += 1
    audit(
        session, who.principal, tenant_id=who.tenant_id, action="branch.updated", target=branch.id
    )
    set_etag(response, branch.version)
    return await branch_out(session, branch)


async def _in_use(session: AsyncSession, branch_id: str) -> bool:
    open_opening = await session.scalar(
        select(Opening.id).where(
            Opening.branch_id == branch_id, Opening.status.in_(("open", "paused"))
        )
    )
    future_slot = await session.scalar(
        select(Slot.id)
        .join(Booking, Booking.slot_id == Slot.id)
        .where(
            Slot.branch_id == branch_id,
            Slot.starts_at > clock.now(),
            Booking.status.in_(scheduling.ACTIVE),
        )
    )
    return bool(open_opening or future_slot)


@router.post("/branches/{branch_id}/archive", summary="Archive (no open opening or future booking)")
async def archive_branch(branch_id: str, session: TenantDB, who: HQ) -> BranchOut:
    branch = await get(session, Branch, branch_id, lock=True)
    if await _in_use(session, branch_id):
        raise Problem(409, "branch-in-use", "Branch has open openings or future slots")
    branch.status = "archived"
    branch.version += 1
    future = (
        await session.scalars(
            select(Slot).where(
                Slot.branch_id == branch_id, Slot.starts_at > clock.now(), Slot.status == "open"
            )
        )
    ).all()
    for slot in future:
        slot.status = "cancelled"
        slot.cancel_reason = "branch archived"
    audit(
        session, who.principal, tenant_id=who.tenant_id, action="branch.archived", target=branch.id
    )
    return await branch_out(session, branch)


@router.post("/branches/{branch_id}/restore", summary="Restore an archived branch")
async def restore_branch(branch_id: str, session: TenantDB, who: HQ) -> BranchOut:
    branch = await get(session, Branch, branch_id, lock=True)
    branch.status = "active"
    branch.version += 1
    return await branch_out(session, branch)


async def _replace_shifts(
    session: AsyncSession, branch: Branch, items: list[dict[str, Any]]
) -> list[ShiftTemplate]:
    for old in (
        await session.scalars(select(ShiftTemplate).where(ShiftTemplate.branch_id == branch.id))
    ).all():
        await session.delete(old)
    rows = []
    for item in items:
        start, end = parse_time(item["start"]), parse_time(item["end"])
        row = ShiftTemplate(
            id=new_id("sht"),
            tenant_id=branch.tenant_id,
            branch_id=branch.id,
            key=item["key"],
            name=item["name"],
            weekdays=list(item["weekdays"]),
            start=start,
            end=end,
            includes_night_hours=overlaps_night(start, end),
        )
        session.add(row)
        rows.append(row)
    await session.flush()
    return rows


@router.get("/branches/{branch_id}/shift-templates", summary="Standard shifts of the branch")
async def get_shift_templates(
    branch_id: str, session: TenantDB, who: Read, response: Response
) -> list[ShiftTemplateOut]:
    who.require("shift_lead", branch_id)
    branch = await get(session, Branch, branch_id)
    set_etag(response, branch.version)
    rows = await session.scalars(
        select(ShiftTemplate)
        .where(ShiftTemplate.branch_id == branch_id)
        .order_by(ShiftTemplate.start)
    )
    return [shift_out(r) for r in rows.all()]


@router.put(
    "/branches/{branch_id}/shift-templates",
    summary="Replace the standard shifts (If-Match = branch ETag)",
    responses=ETAG_ERRORS,
)
async def put_shift_templates(
    branch_id: str,
    body: ShiftTemplatesIn,
    session: TenantDB,
    who: HQ,
    response: Response,
    if_match: IfMatch = None,
) -> list[ShiftTemplateOut]:
    branch = await get(session, Branch, branch_id, lock=True)
    check_if_match(if_match, branch.version)
    rows = await _replace_shifts(session, branch, [s.model_dump() for s in body.items])
    branch.version += 1
    set_etag(response, branch.version)
    return [shift_out(r) for r in rows]


@router.get("/branches/{branch_id}/capacity-templates", summary="Interview and trial capacity")
async def get_capacity_templates(
    branch_id: str, session: TenantDB, who: Read, response: Response
) -> CapacityTemplatesOut:
    who.require("shift_lead", branch_id)
    branch = await get(session, Branch, branch_id)
    set_etag(response, branch.version)
    rows = await session.scalars(
        select(CapacityTemplate)
        .where(CapacityTemplate.branch_id == branch_id)
        .order_by(CapacityTemplate.start)
    )
    return CapacityTemplatesOut(
        items=[capacity_out(r) for r in rows.all()],
        editable="fori.branches:write" in who.principal.scopes
        and not who.is_service
        and who.can("branch_manager", branch_id),
    )


@router.put(
    "/branches/{branch_id}/capacity-templates",
    summary="Replace capacity templates; future slots without bookings are rebuilt",
    responses=PLAN_ETAG_ERRORS,
)
async def put_capacity_templates(
    branch_id: str,
    body: CapacityTemplatesIn,
    session: TenantDB,
    who: BranchManage,
    platform: PlatformDep,
    response: Response,
    if_match: IfMatch = None,
) -> CapacityTemplatesOut:
    who.require("branch_manager", branch_id)
    branch = await get(session, Branch, branch_id, lock=True)
    check_if_match(if_match, branch.version)
    for old in (
        await session.scalars(
            select(CapacityTemplate).where(CapacityTemplate.branch_id == branch_id)
        )
    ).all():
        await session.delete(old)
    await session.flush()
    rows = []
    for item in body.items:
        row = CapacityTemplate(
            id=new_id("cap"),
            tenant_id=who.tenant_id,
            branch_id=branch_id,
            kind=item.kind,
            weekdays=item.weekdays,
            start=parse_time(item.start),
            duration_min=item.duration_min,
            capacity=item.capacity,
            host_user_ids=item.host_user_ids,
            overbook_cap=item.overbook_cap,
            trial_pay=item.trial_pay,
            active=item.active,
        )
        session.add(row)
        rows.append(row)
    await session.flush()
    removed = await scheduling.retire_template_slots(session, branch_id)
    created = await scheduling.generate(
        session, platform, tenant_id=who.tenant_id, branch_ids=[branch_id]
    )
    branch.version += 1
    set_etag(response, branch.version)
    return CapacityTemplatesOut(
        items=[capacity_out(r) for r in rows],
        editable=True,
        slots_created=len(created),
        slots_removed=removed,
    )


def _closure_out(row: BranchClosure, cancelled: int = 0) -> ClosureOut:
    return ClosureOut(
        id=row.id,
        branch_id=row.branch_id,
        day=row.day,
        kind=row.kind,
        start=f"{row.start:%H:%M}" if row.start else None,
        end=f"{row.end:%H:%M}" if row.end else None,
        name=row.name,
        slots_cancelled=cancelled,
    )


@router.get("/branches/{branch_id}/closures", summary="Closures and short days of the branch")
async def list_closures(branch_id: str, session: TenantDB, who: Read) -> list[ClosureOut]:
    who.require("shift_lead", branch_id)
    rows = await session.scalars(
        select(BranchClosure)
        .where(
            (BranchClosure.branch_id == branch_id) | BranchClosure.branch_id.is_(None),
            BranchClosure.day >= clock.now().astimezone(TEHRAN).date() - timedelta(days=30),
        )
        .order_by(BranchClosure.day)
    )
    return [_closure_out(r) for r in rows.all()]


@router.post(
    "/branches/{branch_id}/closures",
    status_code=201,
    summary="Close the branch or shorten a day; affected slots are cancelled with a message",
)
async def create_closure(
    branch_id: str, body: ClosureIn, session: TenantDB, who: BranchManage, platform: PlatformDep
) -> ClosureOut:
    who.require("branch_manager", branch_id)
    await get(session, Branch, branch_id)
    row = BranchClosure(
        id=new_id("cls"),
        tenant_id=who.tenant_id,
        branch_id=branch_id,
        day=body.day,
        kind=body.kind,
        start=parse_time(body.start) if body.start else None,
        end=parse_time(body.end) if body.end else None,
        name=body.name,
    )
    session.add(row)
    slots = (
        await session.scalars(
            select(Slot).where(Slot.branch_id == branch_id, Slot.status == "open")
        )
    ).all()
    cancelled = 0
    for slot in slots:
        local = slot.starts_at.astimezone(TEHRAN)
        if local.date() != body.day:
            continue
        if body.kind == "reduced_hours" and row.start and row.end:
            ends = (local + timedelta(minutes=slot.duration_min)).time()
            if row.start <= local.time() and ends <= row.end:
                continue
        await scheduling.cancel_slot(
            session, platform, slot=slot, reason=body.name or "تعطیلی شعبه"
        )
        cancelled += 1
    audit(
        session,
        who.principal,
        tenant_id=who.tenant_id,
        action="branch.closure_added",
        target=row.id,
        details={"branch_id": branch_id, "slots_cancelled": cancelled},
    )
    await scheduling.flush_staff_notes(session, platform, who.tenant_id)
    return _closure_out(row, cancelled)


@router.delete(
    "/branches/{branch_id}/closures/{closure_id}",
    status_code=204,
    summary="Remove a closure",
    responses=problem_responses(402),
)
async def delete_closure(
    branch_id: str, closure_id: str, session: TenantDB, who: BranchManage, platform: PlatformDep
) -> Response:
    who.require("branch_manager", branch_id)
    row = await get(session, BranchClosure, closure_id)
    if row.branch_id != branch_id:
        raise Problem(404, "not-found", "Not found")
    await session.delete(row)
    await session.flush()
    await scheduling.generate(session, platform, tenant_id=who.tenant_id, branch_ids=[branch_id])
    return Response(status_code=204)


@router.put(
    "/branches/{branch_id}/staff",
    summary="Branch managers and shift leads; relations are written in Core orgs",
)
async def put_staff(
    branch_id: str, body: StaffIn, session: TenantDB, who: Admin, platform: PlatformDep
) -> StaffOut:
    await get(session, Branch, branch_id)
    members = {m.user_id for m in await platform.org_members(who.tenant_id)}
    named = set(body.managers) | set(body.shift_leads)
    # an erased account never comes back, even while a cached member list still names it
    unknown = sorted((named - members) | await tombstones.erased_among(session, named))
    if unknown:
        raise Problem(422, "validation-error", "Not members of the organisation", users=unknown)
    current = (
        await session.scalars(
            select(StaffAssignment).where(
                StaffAssignment.scope_kind == "branch", StaffAssignment.scope_id == branch_id
            )
        )
    ).all()
    wanted = {(u, "manager") for u in body.managers} | {(u, "shift_lead") for u in body.shift_leads}
    have = {(a.user_id, a.role): a for a in current}
    for key, row in have.items():
        if key not in wanted:
            await session.delete(row)
            await platform.authz_delete(
                subject=f"user:{key[0]}",
                relation=key[1],
                object=f"branch:{branch_id}",
                org_id=who.tenant_id,
            )
    for user_id, role in sorted(wanted - set(have)):
        session.add(
            StaffAssignment(
                id=new_id("stf"),
                tenant_id=who.tenant_id,
                user_id=user_id,
                scope_kind="branch",
                scope_id=branch_id,
                role=role,
            )
        )
        await platform.authz_write(
            subject=f"user:{user_id}",
            relation=role,
            object=f"branch:{branch_id}",
            org_id=who.tenant_id,
        )
    audit(
        session,
        who.principal,
        tenant_id=who.tenant_id,
        action="branch.staff_changed",
        target=branch_id,
        details={"managers": len(body.managers), "shift_leads": len(body.shift_leads)},
    )
    return StaffOut(managers=sorted(body.managers), shift_leads=sorted(body.shift_leads))


@router.get(
    "/branches/{branch_id}/poster",
    summary="Branch poster with the fixed QR /b/<code> (SVG, or PDF through Core documents)",
    responses={200: {"content": {"image/svg+xml": {}}}},
)
async def branch_poster(
    branch_id: str,
    session: TenantDB,
    who: BranchManage,
    platform: PlatformDep,
    variant: Annotated[str, Query(pattern="^(color|bw)$")] = "color",
    size: Annotated[str, Query(pattern="^(A4|A5)$")] = "A4",
    format: Annotated[str, Query(pattern="^(svg|pdf)$")] = "svg",
) -> Response:
    who.require("branch_manager", branch_id)
    branch = await get(session, Branch, branch_id, lock=True)
    url = f"{str(get_settings().apply_url).rstrip('/')}/b/{branch.public_code}"
    if not branch.code_locked:
        branch.code_locked = True
        branch.version += 1
    svg = posters.poster(
        headline="استخدام فوری",
        lines=[
            f"شعبه‌ی {branch.name}",
            branch.district or branch.city or "",
            "همه‌ی آگهی‌های باز این شعبه",
        ],
        url=url,
        code=branch.public_code,
        variant=variant,
        size=size,
    )
    if format == "pdf":
        file_id = await platform.render_document(
            template="fori.poster",
            data={"svg": svg, "size": size},
            fmt="pdf",
            org_id=who.tenant_id,
        )
        url = await platform.file_url(file_id, ttl_seconds=300, org_id=who.tenant_id)
        return JSONResponse({"file_id": file_id, "url": url})
    return Response(svg, media_type="image/svg+xml")


@router.get("/branches/{branch_id}/settings", summary="Branch-level settings")
async def get_branch_settings(
    branch_id: str, session: TenantDB, who: RegionWrite, response: Response
) -> config.BranchSettings:
    who.require("region_manager", branch_id)
    branch = await get(session, Branch, branch_id)
    value, version = await config.read(session, "branch", branch_id)
    set_etag(response, version)
    settings = config.BranchSettings.model_validate(value.model_dump())
    settings.interviews_on_holidays = branch.interviews_on_holidays
    return settings


@router.put(
    "/branches/{branch_id}/settings", summary="Branch-level settings", responses=PLAN_ETAG_ERRORS
)
async def put_branch_settings(
    branch_id: str,
    body: config.BranchSettings,
    session: TenantDB,
    who: RegionWrite,
    platform: PlatformDep,
    response: Response,
    if_match: IfMatch = None,
) -> config.BranchSettings:
    who.require("region_manager", branch_id)
    branch = await get(session, Branch, branch_id, lock=True)
    version = await config.write(
        session,
        tenant_id=who.tenant_id,
        group="branch",
        value=body,
        if_match=if_match,
        user_id=who.user_id,
        scope_id=branch_id,
    )
    if branch.interviews_on_holidays != body.interviews_on_holidays:
        branch.interviews_on_holidays = body.interviews_on_holidays
        branch.version += 1
        await scheduling.generate(
            session, platform, tenant_id=who.tenant_id, branch_ids=[branch_id]
        )
    set_etag(response, version)
    return body


# --- regions ------------------------------------------------------------------------------------


async def _region_out(session: AsyncSession, region: Region) -> RegionOut:
    managers = (
        await session.scalars(
            select(StaffAssignment.user_id).where(
                StaffAssignment.scope_kind == "region", StaffAssignment.scope_id == region.id
            )
        )
    ).all()
    count = await session.scalar(
        select(func.count()).select_from(Branch).where(Branch.region_id == region.id)
    )
    return RegionOut(
        id=region.id,
        name=region.name,
        status=region.status,
        manager_user_ids=sorted(managers),
        branch_count=int(count or 0),
        version=region.version,
    )


async def _set_region_managers(
    session: AsyncSession, platform: Any, who: Access, region: Region, users: list[str]
) -> None:
    members = {m.user_id for m in await platform.org_members(who.tenant_id)}
    unknown = sorted((set(users) - members) | await tombstones.erased_among(session, users))
    if unknown:
        raise Problem(422, "validation-error", "Not members of the organisation", users=unknown)
    current = (
        await session.scalars(
            select(StaffAssignment).where(
                StaffAssignment.scope_kind == "region", StaffAssignment.scope_id == region.id
            )
        )
    ).all()
    for row in current:
        if row.user_id not in users:
            await session.delete(row)
            await platform.authz_delete(
                subject=f"user:{row.user_id}",
                relation="manager",
                object=f"region:{region.id}",
                org_id=region.tenant_id,
            )
    have = {r.user_id for r in current}
    for user_id in sorted(set(users) - have):
        session.add(
            StaffAssignment(
                id=new_id("stf"),
                tenant_id=who.tenant_id,
                user_id=user_id,
                scope_kind="region",
                scope_id=region.id,
                role="manager",
            )
        )
        await platform.authz_write(
            subject=f"user:{user_id}",
            relation="manager",
            object=f"region:{region.id}",
            org_id=region.tenant_id,
        )
    await session.flush()


@router.get("/regions", summary="Regions of the organisation")
async def list_regions(session: TenantDB, who: HQRead) -> list[RegionOut]:
    rows = (await session.scalars(select(Region).order_by(Region.name))).all()
    return [await _region_out(session, r) for r in rows]


@router.post(
    "/regions", status_code=201, summary="Create a region", responses=problem_responses(402)
)
async def create_region(
    body: RegionIn, session: TenantDB, who: Admin, platform: PlatformDep, response: Response
) -> RegionOut:
    await billing_region_feature(platform, who)
    region = Region(id=new_id("rgn"), tenant_id=who.tenant_id, name=body.name)
    session.add(region)
    await session.flush()
    await _set_region_managers(session, platform, who, region, body.manager_user_ids)
    set_etag(response, region.version)
    return await _region_out(session, region)


async def billing_region_feature(platform: Any, who: Access) -> None:
    from fori_api.services.billing import require_feature

    await require_feature(platform, who.tenant_id, "region_manager")


@router.get("/regions/{region_id}", summary="One region")
async def get_region(
    region_id: str, session: TenantDB, who: HQRead, response: Response
) -> RegionOut:
    region = await get(session, Region, region_id)
    set_etag(response, region.version)
    return await _region_out(session, region)


@router.patch(
    "/regions/{region_id}", summary="Rename, archive or set managers", responses=ETAG_ERRORS
)
async def update_region(
    region_id: str,
    body: RegionPatch,
    session: TenantDB,
    who: Admin,
    platform: PlatformDep,
    response: Response,
    if_match: IfMatch = None,
) -> RegionOut:
    region = await get(session, Region, region_id, lock=True)
    check_if_match(if_match, region.version)
    if body.name is not None:
        region.name = body.name
    if body.status is not None:
        region.status = body.status
    if body.manager_user_ids is not None:
        await _set_region_managers(session, platform, who, region, body.manager_user_ids)
    region.version += 1
    set_etag(response, region.version)
    return await _region_out(session, region)


@router.get("/calendar/holidays", summary="Official holidays of a Jalali year")
async def holidays(
    session: TenantDB,
    who: Viewer,
    year: Annotated[int, Query(ge=1400, le=1420)] = 1405,
) -> HolidaysOut:
    from fori_api.models.org import HolidayCalendar

    override = await session.get(HolidayCalendar, year)
    if override is not None:
        days = [
            HolidayOut(date=date.fromisoformat(d["date"]), name=d["name"]) for d in override.days
        ]
        version = override.version
    else:
        days = [
            HolidayOut(date=h.day, name=h.name, kind=h.kind) for h in calendar_domain.holidays(year)
        ]
        version = calendar_domain.calendar_version(year)
    return HolidaysOut(year=year, calendar_version=version, days=sorted(days, key=lambda d: d.date))
