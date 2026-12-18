"""The ``fori-distribution`` module: one publication per opening × channel (spec §3, §4, §8).

Adapters on Resana Core v2: Resana's job board (Core ``jobs`` mirrors the opening and confirms
with ``core.job.published``); the company's own Telegram, Bale or Eitaa channel (a connection of
kind ``messenger_channel`` that Core lists; Core's connector ``post`` puts the ad there with an
"apply" button, and ``board:<messenger>`` names one of them); boards with a signed agreement
(``connectors/{provider}``); job boards without an API (``board:divar``, ``board:jobinja`` …), which
Core v2 does not post, so they are published by hand with the guided text pack, a tracking code
and a "posted" task; and the QR poster. Closing an opening closes every channel: the channel's
post is edited to say the ad is filled.

Two things exist only on the old Core (``kadr_platform``) and are off unless
``FORI_LEGACY_CORE_INTEGRATIONS`` is set (ADR 0021): the company's bot connected in the old Core's
integrations hub (also Rubika), and job boards posted by the browser the company paired in the
old Core (the browser companion: posts the ad with the company's own board account, reads its
applicants every few hours and closes it).
"""

import secrets
from datetime import timedelta
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from fori_api import clock
from fori_api.db import SessionMaker, system_session, tenant_session
from fori_api.domain.pay import Pay
from fori_api.domain.text import BOARD_CATEGORY, AdInput, ad_text, guided_pack
from fori_api.errors import Problem
from fori_api.ids import new_id
from fori_api.models.hiring import Opening, Publication, Requisition
from fori_api.models.org import Branch
from fori_api.models.work import Task
from fori_api.platform import Platform
from fori_api.services import messaging, screening
from fori_api.settings import get_settings

log = structlog.get_logger()

TRACKING_ALPHABET = "23456789abcdefghjkmnpqrstuvwxyz"
AUTOMATIC = {"resana", "own_channel", "api", "companion", "qr"}
# the company's Telegram, Bale or Eitaa channel as Core lists it (GET /connections)
CHANNEL_KIND = "messenger_channel"
COMPANION = "companion"
# job boards without an API: the paired browser posts them (old Core), else a person does
COMPANION_BOARDS: dict[str, str] = {
    "divar": "دیوار",
    "jobinja": "جابینجا",
    "e-estekhdam": "ای‌استخدام",
    "karboom": "کاربوم",
    "jobvision": "جاب‌ویژن",
    "irantalent": "ایران‌تلنت",
    "quera": "کوئرا",
}
BOARD_LINKS = ("manage_url", "applicants_url")
OPEN_TASKS = ("queued", "claimed", "running", "attention")
SYNC_EVERY = timedelta(hours=6)
SETTLE_AFTER = timedelta(minutes=10)  # a result Fori did not hear about is looked up after this
BOARD_EMPLOYMENT = {"seasonal": "contract", "temporary": "contract"}
MESSENGERS = ("bale", "telegram", "eitaa", "rubika")  # order tried for "own_channel"
MESSENGER_NAMES = {
    "bale": "کانال بله",
    "telegram": "کانال تلگرام",
    "eitaa": "کانال ایتا",
    "rubika": "کانال روبیکا",
}
HUB = "hub:"  # connection_id of a post made by the company's bot through the old Core's hub
APPLY_BUTTON = "ارسال درخواست"


def legacy_core() -> bool:
    """The old Core's hub and browser companion are used (``FORI_LEGACY_CORE_INTEGRATIONS``)."""
    return get_settings().legacy_core_integrations


def channel_key(name: str) -> str:
    """A channel as Fori names it; a board's own key (``jobinja``) is that board's channel."""
    text = name.strip().lower()
    return f"board:{text}" if text in COMPANION_BOARDS else text


def mode_of(
    channel: str, requested: str | None = None, partnered: frozenset[str] = frozenset()
) -> str:
    """How a channel is published. A job board the company has a partner API for is posted
    through it; otherwise by the browser paired with the company (old Core only, off by default)
    or, as Core v2 has no way to post to it, by hand with the guided pack."""
    if channel.startswith("board:"):
        provider = channel.split(":", 1)[1]
        if provider in COMPANION_BOARDS and requested == "guided_manual":
            return "guided_manual"
        if provider in COMPANION_BOARDS and provider not in partnered:
            return COMPANION if legacy_core() else "guided_manual"
        return "api"
    if channel in ("resana", "own_channel", "guided_manual", "qr"):
        return channel
    raise Problem(422, "validation-error", "Unknown channel", channel=channel)


def board_of(publication: Publication) -> str:
    return publication.channel.split(":", 1)[1] if ":" in publication.channel else ""


def _web(value: Any) -> str | None:
    text = str(value or "").strip()
    return text[:500] if text.startswith(("https://", "http://")) else None


def tracking_code() -> str:
    return "".join(secrets.choice(TRACKING_ALPHABET) for _ in range(6))


def short_link(code: str) -> str:
    return f"{str(get_settings().apply_url).rstrip('/')}/a/{code}"


def public_url(opening: Opening) -> str:
    return f"{str(get_settings().apply_url).rstrip('/')}/j/{opening.slug}"


async def org_name(platform: Platform, tenant_id: str) -> str:
    profile = await platform.org_profile(tenant_id)
    return str(profile.get("name") or "")


async def ad_input(
    session: AsyncSession,
    platform: Platform,
    requisition: Requisition,
    branch: Branch,
    url: str,
) -> AdInput:
    rules, _ = await screening.current_rules(session, requisition)
    pay = requisition.pay
    return AdInput(
        title=requisition.title,
        company=await org_name(platform, requisition.tenant_id),
        branch_name=branch.name,
        city=branch.city or "",
        district=branch.district or branch.name,
        shifts=screening.shifts_of(requisition),
        pay=Pay(
            min=int(pay["min"]),
            max=pay.get("max"),
            period=pay["period"],
            insurance=bool(pay.get("insurance")),
            basis=pay.get("basis"),
        ),
        employment_type=requisition.employment_type,
        documents=list(requisition.required_documents),
        rules=[r for r in rules if r.candidate_text],
        deadline=requisition.deadline,
        apply_url=url,
    )


async def _bot_post(
    platform: Platform,
    publication: Publication,
    *,
    tenant_id: str,
    provider: str,
    text: str,
    reply_to: str | None = None,
) -> dict[str, Any] | None:
    """Old Core: the company's own bot (integrations hub) posts in its channel; ``None`` when
    that messenger is not connected."""
    arguments: dict[str, Any] = {"text": text}
    if reply_to:
        arguments["reply_to"] = reply_to
    else:
        arguments["buttons"] = [
            {"text": APPLY_BUTTON, "url": short_link(publication.tracking_code)}
        ]
    return await platform.integration_call(
        org_id=tenant_id,
        provider=provider,
        action="send_message",
        arguments=arguments,
        idempotency_key=f"pub:{publication.id}:{'closed' if reply_to else 'posted'}",
    )


def _posted(publication: Publication, provider: str, posted: dict[str, Any]) -> None:
    publication.connection_id = f"{HUB}{provider}"
    publication.external_ref = str(posted.get("message_id") or "")[:80] or None
    publication.status = "live"
    publication.posted_at = clock.now()


def own_channels(
    connections: list[dict[str, Any]], provider: str | None = None
) -> list[dict[str, Any]]:
    """The company's Telegram, Bale and Eitaa channels as Core lists them (``GET /connections``):
    working ones only, those of one messenger when ``provider`` is given."""
    return [
        c
        for c in connections
        if c.get("kind") == CHANNEL_KIND
        and c.get("status") == "active"
        and c.get("provider") in MESSENGERS
        and (provider is None or c.get("provider") == provider)
    ]


async def _channel_post(
    platform: Platform,
    publication: Publication,
    *,
    tenant_id: str,
    connection: dict[str, Any],
    text: str,
) -> None:
    """Core posts the ad to the channel behind ``connection`` with an "apply" button that opens
    the tracking link, and keeps the post, so closing the ad can edit it."""
    posted = await platform.connector_action(
        org_id=tenant_id,
        provider=str(connection["provider"]),
        action="post",
        payload={
            "connection_id": str(connection["id"]),
            "text": text,
            "url": short_link(publication.tracking_code),
            "button_label": APPLY_BUTTON,
            "locale": "fa",
        },
        idempotency_key=f"pub:{publication.id}:posted",
    )
    publication.connection_id = str(connection["id"])
    publication.external_ref = str(posted.get("external_ref") or "")[:80] or None
    publication.external_url = _web(posted.get("url"))
    publication.status = "live"
    publication.posted_at = clock.now()


async def partner_boards(platform: Platform, tenant_id: str) -> frozenset[str]:
    """Boards the company has a signed agreement and an API connection with."""
    try:
        connections = await platform.connections(tenant_id)
    except Problem:
        return frozenset()
    return frozenset(str(c.get("provider")) for c in connections if c.get("kind") == "board")


async def _new_publication(
    session: AsyncSession,
    opening: Opening,
    channel: str,
    mode: str | None = None,
    partnered: frozenset[str] = frozenset(),
) -> Publication:
    for _ in range(5):
        code = tracking_code()
        taken = await session.scalar(
            select(Publication.id).where(Publication.tracking_code == code)
        )
        if not taken:
            break
    publication = Publication(
        id=new_id("pub"),
        tenant_id=opening.tenant_id,
        opening_id=opening.id,
        channel=channel,
        mode=mode_of(channel, mode, partnered),
        status="pending",
        tracking_code=code,
    )
    session.add(publication)
    await session.flush()
    return publication


async def _task(
    session: AsyncSession,
    *,
    opening: Opening,
    kind: str,
    ref: str,
    title: str,
    due: timedelta,
    data: dict[str, Any],
) -> None:
    managers = await messaging.branch_staff(session, opening.branch_id, region=False)
    exists = await session.scalar(
        select(Task.id).where(Task.kind == kind, Task.ref == ref, Task.status == "open")
    )
    if exists:
        return
    session.add(
        Task(
            id=new_id("tsk"),
            tenant_id=opening.tenant_id,
            branch_id=opening.branch_id,
            kind=kind,
            ref=ref,
            title=title,
            assignee_id=managers[0] if managers else None,
            due_at=clock.now() + due,
            data=data,
        )
    )


async def publish_channel(
    session: AsyncSession,
    platform: Platform,
    *,
    opening: Opening,
    requisition: Requisition,
    branch: Branch,
    publication: Publication,
) -> Publication:
    """Run the channel's adapter; a failing channel never blocks the others."""
    now = clock.now()
    text = ad_text(
        await ad_input(
            session, platform, requisition, branch, short_link(publication.tracking_code)
        ),
        channel=publication.channel,
    )
    publication.error = None
    try:
        if publication.mode == "resana":
            job = await platform.upsert_job(
                org_id=opening.tenant_id,
                body={
                    "external_id": opening.id,
                    "title": requisition.title,
                    "description_fa": text,
                    "city": branch.city,
                    "employment_type": requisition.employment_type,
                    "apply_url": short_link(publication.tracking_code),
                    "status": "published",
                },
            )
            publication.external_ref = str(job["id"])
            publication.external_url = job.get("url")
            opening.resana_job_id = str(job["id"])
            # live once core.job.published confirms the mirror (a re-publish is already live)
            publication.status = "live" if publication.status == "live" else "published"
            publication.posted_at = now
        elif publication.mode == "own_channel":
            posted: dict[str, Any] | None = None
            if legacy_core():  # the old Core's hub first: a bot the company connected there
                for provider in MESSENGERS:
                    posted = await _bot_post(
                        platform,
                        publication,
                        tenant_id=opening.tenant_id,
                        provider=provider,
                        text=text,
                    )
                    if posted is not None:
                        _posted(publication, provider, posted)
                        break
            if posted is None:
                channels = own_channels(await platform.connections(opening.tenant_id))
                if not channels:
                    publication.status = "unavailable"
                    publication.error = "no company channel connected in integrations"
                else:
                    await _channel_post(
                        platform,
                        publication,
                        tenant_id=opening.tenant_id,
                        connection=channels[0],
                        text=text,
                    )
        elif publication.mode == "api" and publication.channel.split(":", 1)[1] in MESSENGERS:
            provider = publication.channel.split(":", 1)[1]
            posted = None
            if legacy_core():
                posted = await _bot_post(
                    platform, publication, tenant_id=opening.tenant_id, provider=provider, text=text
                )
                if posted is not None:
                    _posted(publication, provider, posted)
            if posted is None:
                channels = own_channels(await platform.connections(opening.tenant_id), provider)
                if not channels:
                    publication.status = "unavailable"
                    publication.error = f"{provider} is not connected in integrations"
                else:
                    await _channel_post(
                        platform,
                        publication,
                        tenant_id=opening.tenant_id,
                        connection=channels[0],
                        text=text,
                    )
        elif publication.mode == "api":
            provider = publication.channel.split(":", 1)[1]
            result = await platform.connector_action(
                org_id=opening.tenant_id,
                provider=provider,
                action="publish",
                payload={"text": text, "tracking_code": publication.tracking_code},
                idempotency_key=f"pub:{publication.id}:posted",
            )
            publication.external_ref = str(result.get("id") or "") or None
            publication.external_url = result.get("url")
            publication.status = "live"
            publication.posted_at = now
        elif publication.mode == COMPANION:
            await _companion_publish(
                session,
                platform,
                opening=opening,
                requisition=requisition,
                branch=branch,
                publication=publication,
            )
        elif publication.mode == "guided_manual":
            publication.status = "awaiting_manual"
            await _task(
                session,
                opening=opening,
                kind="post_guided",
                ref=publication.id,
                title=(
                    f"انتشار آگهی «{requisition.title}» شعبه‌ی {branch.name} در "
                    f"{COMPANION_BOARDS.get(board_of(publication), 'دیوار و سایت‌های کاریابی')}"
                ),
                due=timedelta(hours=24),
                data={"opening_id": opening.id, "publication_id": publication.id},
            )
        elif publication.mode == "qr":
            publication.status = "live"
            publication.posted_at = now
    except Problem as exc:
        publication.status = "failed"
        publication.error = exc.detail or exc.title
        log.warning("publication_failed", publication_id=publication.id, error=exc.slug)
    publication.version += 1
    return publication


async def publish_opening(
    session: AsyncSession,
    platform: Platform,
    *,
    opening: Opening,
    requisition: Requisition,
    branch: Branch,
    channels: list[str],
    modes: dict[str, str] | None = None,
) -> list[Publication]:
    existing = {
        p.channel: p
        for p in (
            await session.scalars(select(Publication).where(Publication.opening_id == opening.id))
        ).all()
    }
    result = []
    partnered = (
        await partner_boards(platform, opening.tenant_id)
        if any(c.split(":", 1)[-1] in COMPANION_BOARDS for c in channels if c not in existing)
        else frozenset()
    )
    for channel in channels:
        mode = (modes or {}).get(channel)
        mode_of(channel, mode)
        publication = existing.get(channel) or await _new_publication(
            session, opening, channel, mode, partnered
        )
        if publication.status in ("live", "published", "awaiting_manual", "publishing"):
            result.append(publication)
            continue
        result.append(
            await publish_channel(
                session,
                platform,
                opening=opening,
                requisition=requisition,
                branch=branch,
                publication=publication,
            )
        )
    return result


async def close_publication(
    session: AsyncSession,
    platform: Platform,
    *,
    publication: Publication,
    opening: Opening,
    requisition: Requisition,
) -> bool:
    """Close one channel; returns True when a person must remove a manual ad (48 h task)."""
    if publication.status in ("closed", "removed"):
        return False
    if publication.mode == COMPANION:
        if legacy_core():
            await _companion_close(platform, publication=publication, requisition=requisition)
        else:  # posted while the old Core's browser companion was on: nothing can close it now
            publication.status, publication.removed_at = "closed", clock.now()
            publication.error = "the browser companion is off: close the ad on the board by hand"
        publication.version += 1
        return False
    filled = f"✅ تکمیل شد؛ آگهی «{requisition.title}» دیگر درخواست نمی‌گیرد."
    try:
        if publication.mode == "resana" and publication.external_ref:
            await platform.set_job_status(
                org_id=opening.tenant_id, job_id=publication.external_ref, status="closed"
            )
        elif (publication.connection_id or "").startswith(HUB) and publication.external_ref:
            await _bot_post(  # old Core: the bot answers under its own post
                platform,
                publication,
                tenant_id=opening.tenant_id,
                provider=(publication.connection_id or "").removeprefix(HUB),
                text=filled,
                reply_to=publication.external_ref,
            )
        elif (
            publication.mode in ("own_channel", "api")
            and publication.external_ref
            and (publication.mode == "own_channel" or board_of(publication) in MESSENGERS)
        ):
            channel = next(
                (
                    c
                    for c in await platform.connections(opening.tenant_id)
                    if c.get("id") == publication.connection_id
                ),
                None,
            )
            if channel is None:
                publication.error = "the company channel is no longer connected in integrations"
            else:  # Core edits the channel's post: the ad now says it is filled
                await platform.connector_action(
                    org_id=opening.tenant_id,
                    provider=str(channel["provider"]),
                    action="update",
                    payload={"external_ref": publication.external_ref, "text": filled},
                    idempotency_key=f"pub:{publication.id}:closed",
                )
        elif publication.mode == "api" and publication.external_ref:
            await platform.connector_action(
                org_id=opening.tenant_id,
                provider=publication.channel.split(":", 1)[1],
                action="close",
                payload={"id": publication.external_ref},
                idempotency_key=f"pub:{publication.id}:closed",
            )
    except Problem as exc:
        publication.error = exc.detail or exc.title
    publication.version += 1
    if publication.mode == "guided_manual" and publication.status == "live":
        publication.status = "removal_pending"
        await _task(
            session,
            opening=opening,
            kind="remove_guided",
            ref=publication.id,
            title=f"حذف آگهی دستی «{requisition.title}» (کد {publication.tracking_code})",
            due=timedelta(hours=48),
            data={"opening_id": opening.id, "publication_id": publication.id},
        )
        return True
    if publication.mode == "guided_manual":
        await _close_tasks(session, publication.id, "post_guided")
    publication.status = "closed"
    publication.removed_at = clock.now()
    return False


async def close_opening_channels(
    session: AsyncSession, platform: Platform, *, opening: Opening, requisition: Requisition
) -> int:
    """Close every channel; manual ads that went live get a "remove the ad" task (48 h)."""
    publications = (
        await session.scalars(select(Publication).where(Publication.opening_id == opening.id))
    ).all()
    tasks = 0
    for publication in publications:
        tasks += await close_publication(
            session, platform, publication=publication, opening=opening, requisition=requisition
        )
    return tasks


async def _close_tasks(session: AsyncSession, ref: str, kind: str) -> None:
    rows = await session.scalars(
        select(Task).where(Task.ref == ref, Task.kind == kind, Task.status.in_(("open", "snoozed")))
    )
    for task in rows.all():
        task.status = "done" if kind != "post_guided" else "cancelled"
        task.completed_at = clock.now()


async def mark_posted(publication: Publication, session: AsyncSession, url: str, user: str) -> None:
    if publication.mode != "guided_manual":
        raise Problem(409, "invalid-transition", "Only guided publications are marked by hand")
    if publication.status not in ("awaiting_manual", "live"):
        raise Problem(409, "invalid-transition", "Not allowed in the current status")
    publication.status = "live"
    publication.external_url = url
    publication.posted_at = clock.now()
    publication.version += 1
    for task in (
        await session.scalars(
            select(Task).where(
                Task.ref == publication.id, Task.kind == "post_guided", Task.status != "done"
            )
        )
    ).all():
        task.status = "done"
        task.completed_by = user
        task.completed_at = clock.now()


async def mark_removed(publication: Publication, session: AsyncSession, user: str) -> None:
    if publication.mode != "guided_manual":
        raise Problem(409, "invalid-transition", "Only guided publications are removed by hand")
    publication.status = "removed"
    publication.removed_at = clock.now()
    publication.version += 1
    for task in (
        await session.scalars(
            select(Task).where(
                Task.ref == publication.id,
                Task.kind.in_(("remove_guided", "post_guided")),
                Task.status != "done",
            )
        )
    ).all():
        task.status = "done"
        task.completed_by = user
        task.completed_at = clock.now()


async def guided(
    session: AsyncSession, platform: Platform, publication: Publication
) -> dict[str, Any]:
    opening = await session.get(Opening, publication.opening_id)
    if opening is None:
        raise Problem(404, "not-found", "Not found")
    requisition = await session.get(Requisition, opening.requisition_id)
    branch = await session.get(Branch, opening.branch_id)
    if requisition is None or branch is None:
        raise Problem(404, "not-found", "Not found")
    link = short_link(publication.tracking_code)
    ad = await ad_input(session, platform, requisition, branch, link)
    return guided_pack(
        ad,
        role_key=requisition.role_template,
        tracking_code=publication.tracking_code,
        short_link=link,
    )


def published_channels(publications: list[Publication]) -> list[dict[str, str]]:
    return [
        {"channel": p.channel, "mode": p.mode}
        for p in publications
        if p.status in ("live", "published", "awaiting_manual", "publishing")
    ]


# --- job boards done by the browser companion ----------------------------------------------------


async def board_job(
    session: AsyncSession,
    platform: Platform,
    *,
    opening: Opening,
    requisition: Requisition,
    branch: Branch,
    publication: Publication,
) -> dict[str, Any]:
    """The ad as the browser companion fills a board's "post a job" form."""
    link = short_link(publication.tracking_code)
    ad = await ad_input(session, platform, requisition, branch, link)
    board = board_of(publication)
    category = BOARD_CATEGORY.get(requisition.role_template or "")
    return {
        "id": opening.id,
        "title": (f"استخدام {ad.title} — {ad.district}"[:50] if board == "divar" else ad.title),
        "description": ad_text(ad, channel=publication.channel),
        "requirements": [],
        "city": ad.city or None,
        "employment_type": BOARD_EMPLOYMENT.get(
            requisition.employment_type, requisition.employment_type
        ),
        "remote_type": "onsite",
        "seniority": None,
        "category": category.rsplit("›", 1)[-1].strip() if category else None,
        "skills": [],
        "salary": {
            "min": ad.pay.min,
            "max": ad.pay.max,
            "currency": "IRR",
            "period": ad.pay.period,
        },
        "headcount": opening.headcount,
        "apply_url": link,
        "company": ad.company or None,
        "careers_url": public_url(opening),
        "locale": "fa",
    }


async def open_task(
    platform: Platform, publication: Publication, kind: str
) -> dict[str, Any] | None:
    tasks = await platform.companion_tasks(
        org_id=publication.tenant_id, ref=publication.id, open_only=True
    )
    return next((t for t in tasks if t.get("kind") == kind and t.get("status") in OPEN_TASKS), None)


async def _companion_publish(
    session: AsyncSession,
    platform: Platform,
    *,
    opening: Opening,
    requisition: Requisition,
    branch: Branch,
    publication: Publication,
) -> None:
    """Queue the ad for the paired browser; the publication is live once the board accepts it."""
    if publication.status == "removal_pending" and (
        await open_task(platform, publication, "remove_job")
    ):
        for task in await platform.companion_tasks(
            org_id=publication.tenant_id, ref=publication.id, open_only=True
        ):
            await platform.companion_cancel(org_id=publication.tenant_id, task_id=task["id"])
        publication.status, publication.error = "live", None
        return
    if await open_task(platform, publication, "publish_job"):
        publication.status = "publishing"
        return
    board = board_of(publication)
    await platform.companion_task(
        org_id=publication.tenant_id,
        task={
            "provider": board,
            "kind": "publish_job",
            "title": f"{requisition.title} · {branch.name} · {COMPANION_BOARDS[board]}"[:200],
            "ref": publication.id,
            "payload": {
                "job": await board_job(
                    session,
                    platform,
                    opening=opening,
                    requisition=requisition,
                    branch=branch,
                    publication=publication,
                ),
                "publication_id": publication.id,
            },
            "idempotency_key": f"publish:{publication.id}:{publication.version}",
        },
    )
    publication.status = "publishing"
    publication.links = {}


async def _companion_close(
    platform: Platform, *, publication: Publication, requisition: Requisition
) -> None:
    """Work still waiting for the browser is cancelled; a live ad is closed by the browser."""
    board = board_of(publication)
    try:
        for task in await platform.companion_tasks(
            org_id=publication.tenant_id, ref=publication.id, open_only=True
        ):
            await platform.companion_cancel(org_id=publication.tenant_id, task_id=task["id"])
    except Problem as exc:
        log.info("companion_cancel_skipped", publication_id=publication.id, error=exc.slug)
    target = (publication.links or {}).get("manage_url") or publication.external_url
    if publication.status not in ("live", "removal_pending") or not target:
        publication.status, publication.error = "closed", None
        publication.removed_at = clock.now()
        return
    name = COMPANION_BOARDS.get(board, board)
    publication.status = "removal_pending"
    try:
        await platform.companion_task(
            org_id=publication.tenant_id,
            task={
                "provider": board,
                "kind": "remove_job",
                "title": f"{name}: بستن آگهی «{requisition.title}»"[:200],
                "ref": publication.id,
                "payload": {
                    "url": target,
                    "external_ref": publication.external_ref,
                    "publication_id": publication.id,
                },
                "idempotency_key": f"remove:{publication.id}:{publication.version}",
            },
        )
    except Problem as exc:
        log.warning("companion_remove_not_queued", publication_id=publication.id, error=exc.slug)
        publication.error = f"the ad on {board} is closed once Resana Core is back"
        return
    publication.error = f"waiting for a paired browser to close the ad on {board}"


async def companion_result(
    session: AsyncSession, platform: Platform, publication: Publication, task: dict[str, Any]
) -> None:
    """Apply what the paired browser reported for one of this publication's tasks."""
    kind, done = task.get("kind"), task.get("status") == "done"
    result = task.get("result") or {}
    now = clock.now()
    if kind == "publish_job":
        if not done:
            if publication.status == "publishing":
                publication.status = "failed"
                publication.error = str(
                    task.get("error") or "the browser companion could not post the ad"
                )[:200]
                publication.version += 1
            return
        url = _web(result.get("url"))
        publication.external_url = url or publication.external_url
        publication.external_ref = (
            str(result.get("external_ref") or "")[:80] or (url or "")[:80] or None
        )
        publication.links = {k: v for k in BOARD_LINKS if (v := _web(result.get(k)))}
        publication.posted_at = publication.posted_at or now
        publication.error = None
        publication.version += 1
        opening = await session.get(Opening, publication.opening_id)
        still_wanted = publication.status not in ("closed", "removed")
        publication.status = "live"
        if not still_wanted or opening is None or opening.status != "open":
            requisition = (
                await session.get(Requisition, opening.requisition_id) if opening else None
            )
            if requisition is not None:
                await _companion_close(platform, publication=publication, requisition=requisition)
        return
    if kind == "remove_job":
        if done:
            publication.status, publication.error = "removed", None
            publication.removed_at = now
        else:
            publication.error = str(
                task.get("error") or "the board did not confirm that the ad is closed"
            )[:200]
        publication.version += 1
        return
    if kind == "sync_applicants" and done:
        from fori_api.services import imports  # imports → apply → distribution

        people = [p for p in result.get("applicants") or [] if isinstance(p, dict)]
        batch = await imports.import_board_applicants(
            session, publication=publication, applicants=people[: imports.MAX_APPLICANTS]
        )
        publication.synced_at = now
        publication.version += 1
        log.info(
            "board_applicants_read",
            publication_id=publication.id,
            created=batch.created,
            updated=batch.updated,
            skipped=batch.skipped,
        )


async def request_sync(
    platform: Platform, publication: Publication, *, key: str | None = None
) -> dict[str, Any] | None:
    """Ask the paired browser to read the ad's applicants; ``None`` when there is nothing to
    read yet (not a live companion ad, or the board's applicants page is not known)."""
    url = (publication.links or {}).get("applicants_url")
    if (
        not legacy_core()
        or publication.mode != COMPANION
        or publication.status != "live"
        or not url
    ):
        return None
    waiting = await open_task(platform, publication, "sync_applicants")
    if waiting is not None:
        return waiting
    board = board_of(publication)
    return await platform.companion_task(
        org_id=publication.tenant_id,
        task={
            "provider": board,
            "kind": "sync_applicants",
            "title": f"{COMPANION_BOARDS.get(board, board)}: متقاضیان آگهی"[:200],
            "ref": publication.id,
            "payload": {"url": url, "publication_id": publication.id},
            "idempotency_key": key or f"sync:{publication.id}:{clock.now():%Y%m%d%H%M%S}",
            "ttl_hours": 12,
        },
    )


async def _settle(session: AsyncSession, platform: Platform, publication: Publication) -> bool:
    """Apply a finished task Fori did not hear about (the event was lost or came early)."""
    wanted = {"publishing": "publish_job", "removal_pending": "remove_job"}.get(publication.status)
    if wanted is None:
        return False
    tasks = [
        t
        for t in await platform.companion_tasks(org_id=publication.tenant_id, ref=publication.id)
        if t.get("kind") == wanted
    ]
    if not tasks:
        if publication.status == "removal_pending":
            opening = await session.get(Opening, publication.opening_id)
            requisition = (
                await session.get(Requisition, opening.requisition_id) if opening else None
            )
            if requisition is not None:
                await _companion_close(platform, publication=publication, requisition=requisition)
                return True
        return False
    latest = tasks[0]
    if latest.get("status") in OPEN_TASKS:
        return False
    full = await platform.companion_get(org_id=publication.tenant_id, task_id=str(latest["id"]))
    if full is None:
        return False
    await companion_result(session, platform, publication, full)
    return True


async def companion_due(sessionmaker: SessionMaker, platform: Platform) -> int:
    """Board ads of every organisation: applicants are read every six hours, and a result Fori
    missed is applied. One organisation's problem never stops the others. Old Core only."""
    if not legacy_core():
        return 0
    now = clock.now()
    async with system_session(sessionmaker) as session:
        rows = (
            await session.execute(
                select(Publication.tenant_id, Publication.id).where(
                    Publication.mode == COMPANION,
                    Publication.status.in_(("live", "publishing", "removal_pending")),
                )
            )
        ).all()
    by_tenant: dict[str, list[str]] = {}
    for tenant_id, publication_id in rows:
        by_tenant.setdefault(tenant_id, []).append(publication_id)
    handled = 0
    for tenant_id, ids in by_tenant.items():
        try:
            async with tenant_session(sessionmaker, tenant_id) as session:
                for publication in (
                    await session.scalars(select(Publication).where(Publication.id.in_(ids)))
                ).all():
                    if publication.status != "live":
                        if now - publication.updated_at >= SETTLE_AFTER:
                            handled += await _settle(session, platform, publication)
                        continue
                    if publication.synced_at and now - publication.synced_at < SYNC_EVERY:
                        continue
                    if await open_task(platform, publication, "sync_applicants"):
                        continue
                    queued = await request_sync(
                        platform, publication, key=f"sync:{publication.id}:{now:%Y%m%d%H}"
                    )
                    handled += queued is not None
        except Exception:  # logged with the tenant; the next organisation still runs
            log.exception("companion_due_failed", tenant_id=tenant_id)
    return handled
