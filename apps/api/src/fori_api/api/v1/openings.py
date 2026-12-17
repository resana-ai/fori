"""Openings (a branch's share and public ad), publications per channel, posters and channels."""

from datetime import timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Query, Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from fori_api import clock
from fori_api.access import Access, access
from fori_api.concurrency import check_if_match, set_etag
from fori_api.deps import PlatformDep, TenantDB
from fori_api.errors import Problem, problem_responses
from fori_api.idempotency import IdempotentRoute
from fori_api.models.hiring import Opening, Publication, Requisition
from fori_api.models.org import Branch
from fori_api.models.scheduling import Booking, Slot
from fori_api.pagination import Cursor, Limit, Page, paginate
from fori_api.platform import Platform
from fori_api.schemas.hiring import (
    AddPublicationIn,
    ChannelOut,
    CompanionTaskOut,
    GuidedPackOut,
    MarkPostedIn,
    OpeningCompanionOut,
    OpeningListItem,
    OpeningOut,
    OpeningPatch,
    PublicationOut,
    PublicationPatch,
    SyncOut,
)
from fori_api.services import distribution, posters, requisitions
from fori_api.services.common import get
from fori_api.services.events import audit
from fori_api.services.scheduling import _live

router = APIRouter(tags=["openings"], route_class=IdempotentRoute)

Read = Annotated[Access, Depends(access("fori.openings:read", "branch_manager", service=True))]
ManagerRead = Annotated[Access, Depends(access("fori.openings:read", "branch_manager"))]
BranchPublish = Annotated[Access, Depends(access("fori.publications:write", "branch_manager"))]
RegionPublish = Annotated[Access, Depends(access("fori.publications:write", "region_manager"))]
HQPublish = Annotated[Access, Depends(access("fori.publications:write", "recruiter"))]
IfMatch = Annotated[str | None, Header(description="ETag of the copy you edited")]


async def free_seats_7d(session: AsyncSession, branch_ids: list[str]) -> dict[str, int]:
    if not branch_ids:
        return {}
    now = clock.now()
    live = (
        select(Booking.slot_id, func.count().label("n"))
        .where(_live(now))
        .group_by(Booking.slot_id)
        .subquery()
    )
    rows = (
        await session.execute(
            select(
                Slot.branch_id,
                func.sum(Slot.effective_capacity - func.coalesce(live.c.n, 0)),
            )
            .outerjoin(live, live.c.slot_id == Slot.id)
            .where(
                Slot.branch_id.in_(branch_ids),
                Slot.kind == "group_interview",
                Slot.status == "open",
                Slot.starts_at > now,
                Slot.starts_at < now + timedelta(days=7),
            )
            .group_by(Slot.branch_id)
        )
    ).all()
    return {b: max(0, int(n or 0)) for b, n in rows}


def publication_out(row: Publication) -> PublicationOut:
    return PublicationOut(
        id=row.id,
        opening_id=row.opening_id,
        channel=row.channel,
        mode=row.mode,
        status=row.status,
        tracking_code=row.tracking_code,
        short_link=distribution.short_link(row.tracking_code),
        external_url=row.external_url,
        views=row.views,
        starts=row.starts,
        applies=row.applies,
        declared_cost={"amount": row.declared_cost, "currency": "IRR"}
        if row.declared_cost is not None
        else None,
        posted_at=row.posted_at,
        removed_at=row.removed_at,
        error=row.error,
        version=row.version,
        links=dict(row.links or {}) if row.mode == distribution.COMPANION else {},
        synced_at=row.synced_at,
    )


async def _publications(
    session: AsyncSession, opening_ids: list[str]
) -> dict[str, list[Publication]]:
    rows = (
        await session.scalars(
            select(Publication)
            .where(Publication.opening_id.in_(opening_ids))
            .order_by(Publication.created_at)
        )
    ).all()
    grouped: dict[str, list[Publication]] = {o: [] for o in opening_ids}
    for row in rows:
        grouped[row.opening_id].append(row)
    return grouped


def _branch(branch: Branch | None) -> dict[str, Any]:
    if branch is None:
        return {}
    return {"id": branch.id, "name": branch.name, "city": branch.city, "district": branch.district}


async def opening_out(session: AsyncSession, opening: Opening) -> OpeningOut:
    requisition = await get(session, Requisition, opening.requisition_id)
    branch = await session.get(Branch, opening.branch_id)
    pubs = (await _publications(session, [opening.id]))[opening.id]
    seats = await free_seats_7d(session, [opening.branch_id])
    return OpeningOut(
        id=opening.id,
        requisition_id=opening.requisition_id,
        title=requisition.title,
        branch=_branch(branch),
        headcount=opening.headcount,
        filled_count=opening.filled_count,
        status=opening.status,
        suspended=opening.suspended,
        slug=opening.slug,
        public_url=distribution.public_url(opening),
        published_at=opening.published_at,
        closed_at=opening.closed_at,
        close_reason=opening.close_reason,
        poster_stale=opening.poster_stale,
        free_seats_7d=seats.get(opening.branch_id, 0),
        publications=[publication_out(p) for p in pubs],
        version=opening.version,
    )


async def _opening(
    session: AsyncSession, opening_id: str, who: Access, label: str, *, lock: bool = False
) -> Opening:
    opening = await get(session, Opening, opening_id, lock=lock)
    who.require(label, opening.branch_id)
    return opening


@router.get("/openings", summary="Openings per branch with share, filled, free seats and channels")
async def list_openings(
    session: TenantDB,
    who: Read,
    branch_ids: Annotated[list[str] | None, Query()] = None,
    region_id: str | None = None,
    requisition_id: str | None = None,
    status: Annotated[str, Query(pattern="^(open|paused|filled|closed|draft)$")] = "open",
    limit: Limit = 20,
    cursor: Cursor = None,
) -> Page[OpeningListItem]:
    stmt = select(Opening).where(Opening.status == status)
    scope = who.branches("branch_manager")
    if scope is not None:
        stmt = stmt.where(Opening.branch_id.in_(scope))
    if branch_ids:
        stmt = stmt.where(Opening.branch_id.in_(branch_ids))
    if region_id:
        stmt = stmt.where(
            Opening.branch_id.in_(select(Branch.id).where(Branch.region_id == region_id))
        )
    if requisition_id:
        stmt = stmt.where(Opening.requisition_id == requisition_id)
    rows, next_cursor = await paginate(
        session, stmt, created_at=Opening.created_at, id_=Opening.id, limit=limit, cursor=cursor
    )
    titles = {
        r.id: r.title
        for r in (
            await session.scalars(
                select(Requisition).where(Requisition.id.in_({o.requisition_id for o in rows}))
            )
        ).all()
    }
    branches = {
        b.id: b
        for b in (
            await session.scalars(select(Branch).where(Branch.id.in_({o.branch_id for o in rows})))
        ).all()
    }
    seats = await free_seats_7d(session, list({o.branch_id for o in rows}))
    pubs = await _publications(session, [o.id for o in rows])
    return Page(
        items=[
            OpeningListItem(
                opening_id=o.id,
                requisition_id=o.requisition_id,
                title=titles.get(o.requisition_id, ""),
                branch=_branch(branches.get(o.branch_id)),
                headcount=o.headcount,
                filled_count=o.filled_count,
                free_seats_7d=seats.get(o.branch_id, 0),
                publications=[
                    {"channel": p.channel, "mode": p.mode, "status": p.status} for p in pubs[o.id]
                ],
                status=o.status,
            )
            for o in rows
        ],
        next_cursor=next_cursor,
    )


@router.get("/openings/{opening_id}", summary="One branch's opening")
async def get_opening(
    opening_id: str, session: TenantDB, who: ManagerRead, response: Response
) -> OpeningOut:
    opening = await _opening(session, opening_id, who, "branch_manager")
    set_etag(response, opening.version)
    return await opening_out(session, opening)


@router.patch(
    "/openings/{opening_id}",
    summary="Change one branch's share or status (If-Match)",
    responses=problem_responses(402, 412, 428),
)
async def update_opening(
    opening_id: str,
    body: OpeningPatch,
    session: TenantDB,
    who: RegionPublish,
    platform: PlatformDep,
    response: Response,
    if_match: IfMatch = None,
) -> OpeningOut:
    opening = await _opening(session, opening_id, who, "region_manager", lock=True)
    check_if_match(if_match, opening.version)
    requisition = await get(session, Requisition, opening.requisition_id, lock=True)
    if body.headcount is not None and body.headcount != opening.headcount:
        others = [
            (o.branch_id, o.headcount)
            for o in await requisitions.openings_of(session, requisition.id)
            if o.id != opening.id and o.status != "closed"
        ]
        await requisitions.put_allocations(
            session,
            platform,
            requisition,
            [*others, (opening.branch_id, body.headcount)],
            "opening edit",
            who,
        )
    if body.status is not None:
        await _set_status(session, platform, requisition, opening, body.status)
    set_etag(response, opening.version)
    return await opening_out(session, opening)


async def _set_status(
    session: AsyncSession,
    platform: Platform,
    requisition: Requisition,
    opening: Opening,
    target: str,
) -> None:
    if target == opening.status:
        return
    if target == "open":
        if requisition.status not in ("open", "filled"):
            raise Problem(409, "invalid-transition", "Open the requisition first")
        if opening.filled_count >= opening.headcount:
            raise Problem(409, "invalid-transition", "Raise the headcount first")
        await requisitions.open_opening(
            session,
            platform,
            requisition=requisition,
            opening=opening,
            channels=requisition.channels,
        )
        if requisition.status == "filled":
            requisition.status = "open"
    elif target == "paused":
        if opening.status != "open":
            raise Problem(409, "invalid-transition", "Not allowed in the current status")
        await requisitions.close_opening(
            session, platform, requisition=requisition, opening=opening, reason="paused"
        )
    elif target == "closed":
        await requisitions.close_opening(
            session, platform, requisition=requisition, opening=opening, reason="closed"
        )


@router.post("/openings/{opening_id}/pause", summary="Pause one branch's ad")
async def pause_opening(
    opening_id: str, session: TenantDB, who: BranchPublish, platform: PlatformDep
) -> OpeningOut:
    opening = await _opening(session, opening_id, who, "branch_manager", lock=True)
    requisition = await get(session, Requisition, opening.requisition_id)
    await _set_status(session, platform, requisition, opening, "paused")
    audit(
        session, who.principal, tenant_id=who.tenant_id, action="opening.paused", target=opening.id
    )
    return await opening_out(session, opening)


@router.post("/openings/{opening_id}/close", summary="Close one branch's ad in every channel")
async def close_opening(
    opening_id: str, session: TenantDB, who: RegionPublish, platform: PlatformDep
) -> OpeningOut:
    opening = await _opening(session, opening_id, who, "region_manager", lock=True)
    requisition = await get(session, Requisition, opening.requisition_id)
    await _set_status(session, platform, requisition, opening, "closed")
    audit(
        session, who.principal, tenant_id=who.tenant_id, action="opening.closed", target=opening.id
    )
    return await opening_out(session, opening)


@router.post(
    "/openings/{opening_id}/reopen",
    summary="Reopen one branch's ad",
    responses=problem_responses(402),
)
async def reopen_opening(
    opening_id: str, session: TenantDB, who: RegionPublish, platform: PlatformDep
) -> OpeningOut:
    opening = await _opening(session, opening_id, who, "region_manager", lock=True)
    requisition = await get(session, Requisition, opening.requisition_id, lock=True)
    await _set_status(session, platform, requisition, opening, "open")
    audit(
        session,
        who.principal,
        tenant_id=who.tenant_id,
        action="opening.reopened",
        target=opening.id,
    )
    return await opening_out(session, opening)


@router.get("/openings/{opening_id}/publications", summary="Status and stats per channel")
async def list_publications(
    opening_id: str, session: TenantDB, who: ManagerRead
) -> list[PublicationOut]:
    opening = await _opening(session, opening_id, who, "branch_manager")
    return [publication_out(p) for p in (await _publications(session, [opening.id]))[opening.id]]


@router.post(
    "/openings/{opening_id}/publications",
    status_code=201,
    summary="Add a channel to one branch's ad",
)
async def add_publication(
    opening_id: str,
    body: AddPublicationIn,
    session: TenantDB,
    who: HQPublish,
    platform: PlatformDep,
) -> PublicationOut:
    opening = await _opening(session, opening_id, who, "recruiter", lock=True)
    requisition = await get(session, Requisition, opening.requisition_id)
    branch = await get(session, Branch, opening.branch_id)
    if opening.status != "open":
        raise Problem(409, "opening-closed", "This opening is closed")
    [publication] = await distribution.publish_opening(
        session,
        platform,
        opening=opening,
        requisition=requisition,
        branch=branch,
        channels=[body.channel],
        modes={body.channel: body.mode} if body.mode else None,
    )
    if body.channel not in requisition.channels:
        requisition.channels = [*requisition.channels, body.channel]
    return publication_out(publication)


@router.get(
    "/openings/{opening_id}/poster",
    summary="A4/A5 poster of one branch's ad with its QR (qr channel tracking code)",
    responses={200: {"content": {"image/svg+xml": {}}}},
)
async def opening_poster(
    opening_id: str,
    session: TenantDB,
    who: BranchPublish,
    platform: PlatformDep,
    variant: Annotated[str, Query(pattern="^(color|bw)$")] = "color",
    size: Annotated[str, Query(pattern="^(A4|A5)$")] = "A4",
) -> Response:
    opening = await _opening(session, opening_id, who, "branch_manager", lock=True)
    requisition = await get(session, Requisition, opening.requisition_id)
    branch = await get(session, Branch, opening.branch_id)
    publication = await session.scalar(
        select(Publication).where(Publication.opening_id == opening.id, Publication.channel == "qr")
    )
    if publication is None:
        if opening.status != "open":
            raise Problem(409, "opening-closed", "This opening is closed")
        [publication] = await distribution.publish_opening(
            session,
            platform,
            opening=opening,
            requisition=requisition,
            branch=branch,
            channels=["qr"],
        )
    opening.poster_stale = False
    branch.code_locked = True
    pay = requisitions.pay_of(requisition)
    svg = posters.poster(
        headline=f"استخدام {requisition.title}",
        lines=[f"شعبه‌ی {branch.name}", pay.display(), "بدون رزومه، وقت مصاحبه همان لحظه"],
        url=distribution.short_link(publication.tracking_code),
        code=publication.tracking_code,
        variant=variant,
        size=size,
    )
    return Response(svg, media_type="image/svg+xml")


async def _publication(
    session: AsyncSession, publication_id: str, who: Access, label: str, *, lock: bool = False
) -> Publication:
    publication = await get(session, Publication, publication_id, lock=lock)
    opening = await get(session, Opening, publication.opening_id)
    who.require(label, opening.branch_id)
    return publication


@router.post("/publications/{publication_id}/mark-posted", summary="I posted the guided ad")
async def mark_posted(
    publication_id: str, body: MarkPostedIn, session: TenantDB, who: BranchPublish
) -> PublicationOut:
    publication = await _publication(session, publication_id, who, "branch_manager", lock=True)
    await distribution.mark_posted(publication, session, body.external_url, who.user_id)
    audit(
        session,
        who.principal,
        tenant_id=who.tenant_id,
        action="publication.posted",
        target=publication.id,
    )
    return publication_out(publication)


@router.post("/publications/{publication_id}/mark-removed", summary="I removed the guided ad")
async def mark_removed(
    publication_id: str, session: TenantDB, who: BranchPublish
) -> PublicationOut:
    publication = await _publication(session, publication_id, who, "branch_manager", lock=True)
    await distribution.mark_removed(publication, session, who.user_id)
    audit(
        session,
        who.principal,
        tenant_id=who.tenant_id,
        action="publication.removed",
        target=publication.id,
    )
    return publication_out(publication)


@router.get(
    "/openings/{opening_id}/companion",
    summary="What the paired browser is doing for this branch's board ads (old Core only)",
)
async def opening_companion(
    opening_id: str, session: TenantDB, who: ManagerRead, platform: PlatformDep
) -> OpeningCompanionOut:
    opening = await _opening(session, opening_id, who, "branch_manager")
    if not distribution.legacy_core():
        return OpeningCompanionOut(available=False, status=None, tasks=[])
    refs = {
        p.id
        for p in (await _publications(session, [opening.id]))[opening.id]
        if p.mode == distribution.COMPANION
    }
    try:
        status = await platform.companion_status(who.tenant_id)
        tasks = [
            t for t in await platform.companion_tasks(org_id=who.tenant_id) if t.get("ref") in refs
        ]
    except Problem:
        return OpeningCompanionOut(available=False, status=None, tasks=[])
    return OpeningCompanionOut(
        available=status is not None,
        status=status,
        tasks=[
            CompanionTaskOut(
                id=str(t["id"]),
                publication_id=t.get("ref"),
                kind=str(t.get("kind")),
                provider=str(t.get("provider")),
                status=str(t.get("status")),
                progress=t.get("progress"),
                attention=t.get("attention"),
                error=t.get("error"),
                created_at=t.get("created_at"),
            )
            for t in tasks
        ],
    )


@router.post(
    "/publications/{publication_id}/sync",
    status_code=202,
    summary="Read the board ad's applicants now (the paired browser does it)",
    responses=problem_responses(409),
)
async def sync_publication(
    publication_id: str, session: TenantDB, who: BranchPublish, platform: PlatformDep
) -> SyncOut:
    publication = await _publication(session, publication_id, who, "branch_manager")
    task = await distribution.request_sync(platform, publication)
    if task is None:
        raise Problem(
            409,
            "conflict",
            "Only a live board ad posted by the browser companion (the old Core's, "
            "FORI_LEGACY_CORE_INTEGRATIONS), whose applicants page is known, is read",
        )
    audit(
        session,
        who.principal,
        tenant_id=who.tenant_id,
        action="publication.sync_requested",
        target=publication.id,
    )
    return SyncOut(publication_id=publication.id, queued=True, task_id=str(task["id"]))


@router.get("/publications/{publication_id}/guided-pack", summary="Text pack for manual posting")
async def guided_pack(
    publication_id: str, session: TenantDB, who: BranchPublish, platform: PlatformDep
) -> GuidedPackOut:
    publication = await _publication(session, publication_id, who, "branch_manager")
    pack = await distribution.guided(session, platform, publication)
    return GuidedPackOut(publication_id=publication.id, **pack)


@router.patch(
    "/publications/{publication_id}",
    summary="Record the declared cost or the external link",
    responses=problem_responses(412, 428),
)
async def update_publication(
    publication_id: str,
    body: PublicationPatch,
    session: TenantDB,
    who: HQPublish,
    response: Response,
    if_match: IfMatch = None,
) -> PublicationOut:
    publication = await _publication(session, publication_id, who, "recruiter", lock=True)
    check_if_match(if_match, publication.version)
    if body.declared_cost is not None:
        publication.declared_cost = body.declared_cost
    if body.external_url is not None:
        publication.external_url = body.external_url
    publication.version += 1
    set_etag(response, publication.version)
    return publication_out(publication)


@router.delete(
    "/publications/{publication_id}", status_code=204, summary="Take the ad off one channel"
)
async def delete_publication(
    publication_id: str, session: TenantDB, who: HQPublish, platform: PlatformDep
) -> Response:
    publication = await _publication(session, publication_id, who, "recruiter", lock=True)
    opening = await get(session, Opening, publication.opening_id)
    requisition = await get(session, Requisition, opening.requisition_id)
    await distribution.close_publication(
        session, platform, publication=publication, opening=opening, requisition=requisition
    )
    return Response(status_code=204)


@router.get("/channels", summary="Channels available to the organisation")
async def list_channels(
    session: TenantDB, who: HQPublish, platform: PlatformDep
) -> list[ChannelOut]:
    try:
        connections = await platform.connections(who.tenant_id)
    except Problem:
        connections = []  # Resana, the QR poster and the boards still work
    own = distribution.own_channels(connections)
    boards = [c for c in connections if c.get("kind") == "board"]
    legacy = distribution.legacy_core()
    hub = (
        {
            str(c.get("provider"))
            for c in await platform.hub_connections(who.tenant_id)
            if c.get("status") == "active" and not c.get("legacy")
        }
        if legacy
        else set()
    )
    bots = [p for p in distribution.MESSENGERS if p in hub]
    channels = [
        ChannelOut(channel="resana", mode="resana", name="رسانا", available=True),
        ChannelOut(
            channel="own_channel",
            mode="own_channel",
            name=distribution.MESSENGER_NAMES.get(bots[0], bots[0])
            if bots
            else str(own[0].get("display_name") or own[0]["provider"])
            if own
            else "کانال بله/تلگرام شرکت",
            available=bool(own or bots),
            connection_id=f"{distribution.HUB}{bots[0]}"
            if bots
            else (str(own[0]["id"]) if own else None),
            note=None if own or bots else "کانال را در بخش اتصال‌های رسانا وصل کنید",
        ),
        ChannelOut(channel="qr", mode="qr", name="پوستر QR", available=True),
    ]
    partnered = {str(b["provider"]) for b in boards}
    browsers = await platform.companion_status(who.tenant_id) if legacy else None
    for provider, name in distribution.COMPANION_BOARDS.items():
        if provider in partnered:
            continue
        if legacy:
            channels.append(
                ChannelOut(
                    channel=f"board:{provider}",
                    mode=distribution.COMPANION,
                    name=name,
                    available=True,
                    note=None
                    if browsers and browsers.get("online")
                    else "مرورگری که به رسانا وصل است آگهی را با حساب خود شرکت منتشر می‌کند",
                    companion=browsers,
                )
            )
        else:  # Core v2 cannot post to a board: a person does, from the text pack
            channels.append(
                ChannelOut(
                    channel=f"board:{provider}",
                    mode="guided_manual",
                    name=name,
                    available=True,
                    note=(
                        "این سایت راه خودکار ندارد: متن و لینک آماده است؛ "
                        "خودتان منتشر کنید و «منتشر کردم» را بزنید"
                    ),
                )
            )
    channels += [
        ChannelOut(
            channel=f"board:{b['provider']}",
            mode="api",
            name=str(b.get("display_name") or b["provider"]),
            available=True,
            connection_id=b["id"],
        )
        for b in boards
    ]
    # each messenger the company connected, as a channel of its own
    named = {p: [c for c in own if c["provider"] == p] for p in distribution.MESSENGERS}
    channels += [
        ChannelOut(
            channel=f"board:{provider}",
            mode="api",
            name=distribution.MESSENGER_NAMES[provider],
            available=True,
            connection_id=f"{distribution.HUB}{provider}" if provider in bots else conns[0]["id"],
        )
        for provider, conns in named.items()
        if provider in bots or conns
    ]
    return channels
