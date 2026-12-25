"""Fori uninstalled for an organisation in Resana and installed again, end to end on the real Core.

An admin uninstalls Fori in Core; Core announces it (``core.product.uninstalled``) and refuses Fori's
service token for the organisation from then on. Fori pauses the organisation's channels and queued
texts, its scheduler and jobs skip it, its public pages say the opening is paused, and the console
shows a banner. The admin installs Fori again; Core announces it and everything resumes.
"""

import asyncio
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from fori_api.db import system_session
from fori_api.jobs import JobContext, each_tenant
from fori_api.models.hiring import Publication
from fori_api.models.org import Branch
from fori_api.models.platform import OrgInstall
from fori_api.models.scheduling import ScheduledMessage
from fori_api.services import installs
from fori_api.settings import get_settings
from fori_scheduler import loops

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


def since(moment: datetime) -> Callable[[dict[str, Any]], bool]:
    """Events Core published at or after ``moment`` (the bus also holds earlier installs)."""

    def after(event: dict[str, Any]) -> bool:
        return datetime.fromisoformat(str(event["time"]).replace("Z", "+00:00")) >= moment

    return after


def not_a_code(text: str) -> bool:
    """Fori's own texts, not Resana's sign-in code from the apply step (it may arrive late)."""
    return "کد رسانا" not in text


async def state(app: Any, org: str) -> tuple[dict[str, str], dict[str, tuple[str, str | None]]]:
    """The organisation's texts (id → status) and channels (id → status, status before)."""
    async with system_session(app.state.sessionmaker) as session:
        texts = (
            await session.execute(
                select(ScheduledMessage.id, ScheduledMessage.status).where(
                    ScheduledMessage.tenant_id == org
                )
            )
        ).all()
        channels = (
            await session.execute(
                select(Publication.id, Publication.status, Publication.suspended_from).where(
                    Publication.tenant_id == org
                )
            )
        ).all()
    return {i: s for i, s in texts}, {i: (s, f) for i, s, f in channels}


async def served_tenants(app: Any) -> set[str]:
    """The organisations a scheduled job (``each_tenant``) works for."""
    seen: set[str] = set()

    async def work(session: Any, tenant_id: str) -> int:
        seen.add(tenant_id)
        return 0

    context = JobContext(get_settings(), app.state.sessionmaker, app.state.platform)
    await each_tenant(context, Branch.tenant_id, work)
    return seen


async def test_uninstalling_fori_in_resana_pauses_the_organisation_and_a_reinstall_resumes(
    app: Any, client: AsyncClient, as_user: Any, people: Any, world: dict[str, Any], h: Any
) -> None:
    core, org = people.core, people.org("org_test")
    admin = core.people["usr_admin"]
    sessionmaker, platform = app.state.sessionmaker, app.state.platform

    # an applicant books an interview: the booking text and its reminders wait in the queue
    result = await h.apply_to(client, world, phone=h.PHONE)
    token = result["candidate_token"]
    slot = next(s for s in result["slots"] if s["branch_id"] == world["a"])
    held = await h.ok(
        await client.post(
            f"/v1/public/applications/{token}/bookings",
            json={"slot_id": slot["slot_id"]},
            headers=h.key(),
        )
    )
    await h.ok(
        await client.post(
            f"/v1/public/applications/{token}/bookings",
            json={"hold_token": held["hold_token"]},
            headers=h.key(),
        )
    )
    texts, channels = await state(app, org)
    queued = {i for i, s in texts.items() if s == "pending"}
    live = {i: s for i, (s, _) in channels.items() if s in installs.LIVE_CHANNELS}
    assert queued, "the booking text is queued"
    assert live, "the opening is live on its channels"
    assert org in await served_tenants(app)

    # an admin uninstalls Fori in Resana; Core announces it
    moment = datetime.now(UTC)
    await asyncio.to_thread(core.set_installed, org, admin, installed=False)
    try:
        uninstalled = await h.deliver(
            app,
            "core.product.uninstalled",
            lambda e: e["data"].get("org_id") == org and since(moment)(e),
        )
        assert uninstalled["data"]["product"] == "fori"

        texts, channels = await state(app, org)
        assert {i: texts[i] for i in queued} == dict.fromkeys(queued, "suspended")
        assert {i: channels[i] for i in live} == {i: ("suspended", s) for i, s in live.items()}
        # what was already over stays as it was
        assert all(channels[i][0] not in installs.LIVE_CHANNELS for i in set(channels) - set(live))

        # the loops leave the organisation alone: no text goes out, no job works for it
        sent_before = time.time()
        await loops.messages(sessionmaker, platform)
        assert {i: (await state(app, org))[0][i] for i in queued} == dict.fromkeys(
            queued, "suspended"
        )
        await h.no_sms(h.PHONE, not_a_code, after=sent_before)
        assert org not in await served_tenants(app)
        assert org not in await loops._branches_by_tenant(sessionmaker)

        # the console shows the banner; the public page says the opening is paused, without Core
        as_user("usr_admin")
        assert (await h.ok(await client.get("/v1/me")))["installed"] is False
        page = await h.ok(await client.get(f"/v1/public/openings/{world['slug_a']}"))
        assert page["status"] == "paused"
        assert page["questions"] is None

        # the same announcement again (a producer retry) changes nothing
        async with system_session(sessionmaker) as session:
            recorded = await session.get(OrgInstall, org)
            assert recorded is not None
            assert not recorded.installed
            again = await installs.record(session, org, installed=False, at=recorded.changed_at)
        assert again is None
    finally:
        # the admin installs Fori again; Core announces it
        await asyncio.to_thread(core.set_installed, org, admin, installed=True)
        reinstalled = await h.deliver(
            app,
            "core.product.installed",
            lambda e: e["data"].get("org_id") == org and since(moment)(e),
        )
    assert reinstalled["data"]["source"] == "owner"

    texts, channels = await state(app, org)
    assert {i: texts[i] for i in queued} == dict.fromkeys(queued, "pending")
    assert {i: channels[i] for i in live} == {i: (s, None) for i, s in live.items()}
    assert (await h.ok(await client.get("/v1/me")))["installed"] is True
    page = await h.ok(await client.get(f"/v1/public/openings/{world['slug_a']}"))
    assert page["status"] == "open"
    assert org in await served_tenants(app)
    assert org in await loops._branches_by_tenant(sessionmaker)

    # the queue resumes: the booking text goes out through Core now
    resumed = time.time()
    await loops.messages(sessionmaker, platform)
    texts, _ = await state(app, org)
    assert "sent" in {texts[i] for i in queued}
    assert await h.sms(h.PHONE, not_a_code, after=resumed)
