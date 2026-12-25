"""Core's account erasure and organisation closure, end to end on the real Core: a person who
manages a branch and applied from Resana's board deletes their account, Core's scheduler job erases
it, and Fori forgets them and answers the data request with counts only; replays bring nothing
back. An owner closes an organisation and Fori stops serving it."""

import asyncio
import json
import re
import uuid
from typing import Any

import asyncpg
import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import func, select

from fori_api.db import system_session
from fori_api.events.consumer import handle
from fori_api.events.handlers import HANDLERS
from fori_api.models.candidates import Applicant, Application, ApplySession
from fori_api.models.hiring import Publication, Requisition
from fori_api.models.org import StaffAssignment
from fori_api.models.platform import ClosedOrg, ErasedUser
from fori_api.models.work import InboxThread, SavedView
from fori_common.cloudevents import dumps

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


async def replay(app: Any, event: dict[str, Any]) -> bool:
    """The same event delivered again under a new id (a producer retry or a re-published
    backlog): the consumer's de-duplication does not catch it, the tombstone must."""
    again = {**event, "id": f"evt_replay_{uuid.uuid4().hex}"}
    return await handle(app.state.sessionmaker, app.state.platform, HANDLERS, dumps(again))


async def core_dsr(owner_url: str, dsr_id: str) -> dict[str, Any]:
    """Core's own record of the data request (its database, read-only): what each product
    answered."""
    connection = await asyncpg.connect(
        owner_url.replace("+asyncpg", "").rsplit("/", 1)[0] + "/core"
    )
    try:
        row = await connection.fetchrow(
            "SELECT status, results FROM platform.dsr_requests WHERE id = $1", dsr_id
        )
    finally:
        await connection.close()
    assert row is not None
    results = row["results"]
    return {
        "status": row["status"],
        "results": json.loads(results) if isinstance(results, str) else results,
    }


async def test_an_erased_account_is_forgotten_and_never_comes_back(
    app: Any,
    client: AsyncClient,
    as_user: Any,
    people: Any,
    world: dict[str, Any],
    database_urls: tuple[str, str],
    h: Any,
) -> None:
    core = people.core
    leaving = await asyncio.to_thread(core.sign_up, "usr_leaving", "پرستو رفیعی")
    await asyncio.to_thread(
        core.add_member, core.orgs["org_test"], core.people["usr_admin"], leaving, "hiring_manager"
    )
    phone = h.e164(h.PHONE)
    await asyncio.to_thread(core.verify_phone, leaving, phone)

    # they manage branch B, keep a private view and answer an applicant's message there
    as_user("usr_admin")
    await h.ok(
        await client.put(
            f"/v1/branches/{world['b']}/staff",
            json={"managers": [people.uid("usr_manager_b"), leaving.sub]},
        )
    )
    other = await h.apply_to(client, world, phone="09127770002", branches=[world["b"]])
    await h.ok(
        await client.post(
            f"/v1/public/applications/{other['candidate_token']}/messages",
            json={"text": "ساعت مصاحبه را می‌شود عوض کرد؟"},
            headers=h.key(),
        ),
        201,
    )
    as_user("usr_leaving")
    await h.ok(
        await client.post(
            "/v1/saved-views",
            json={"name": "امروز من", "resource": "applications", "filters": {"status": "booked"}},
        ),
        201,
    )
    thread_id = (await h.ok(await client.get("/v1/inbox")))[0]["id"]
    await h.ok(
        await client.post(
            f"/v1/inbox/{thread_id}/replies", json={"template": "thanks"}, headers=h.key()
        ),
        201,
    )

    # ... and they applied to the company's opening on Resana's board with their account
    as_user("usr_admin")
    opening_id = world["openings"][world["a"]]
    published = await h.deliver(
        app, "core.job.published", lambda e: e["data"].get("external_id") == opening_id
    )
    await asyncio.to_thread(core.apply_on_board, leaving, published["data"]["job_id"], phone)
    created = await h.deliver(
        app,
        "core.application.created",
        lambda e: e["data"].get("external_job_id") == opening_id,
    )
    text = await h.sms(phone, lambda t: "session=" in t)
    session_match = re.search(r"session=([A-Za-z0-9_]+)", text)
    assert session_match
    applied = await h.ok(
        await client.post(
            "/v1/public/applications",
            json={
                "apply_session_id": session_match.group(1),
                "requisition_id": world["requisition_id"],
                "otp_verification": await h.verified_phone(client, phone),
                "name": "پرستو رفیعی",
                "branch_prefs": [world["a"]],
                "shift_availability": ["morning", "evening"],
                "answers": [
                    {"question_id": "legal_age_band", "value": "adult"},
                    {"question_id": "shift_coverage", "value": 4},
                    {"question_id": "experience_same_role", "value": "under_1y"},
                ],
                "consent": {"notice_version": "fori-notice-1405-11", "pool_opt_in": False},
            },
            headers={**h.key(), **h.ip_of(phone)},
        ),
        201,
    )
    async with system_session(app.state.sessionmaker) as session:
        application = await session.get(Application, applied["application_id"])
        assert application is not None
        applicant = await session.get(Applicant, application.applicant_id)
        assert applicant is not None
        # the board application and the Resana account are linked
        assert application.resana_application_id == created["data"]["application_id"]
        assert applicant.resana_user_id == leaving.sub
        thread = await session.get(InboxThread, thread_id)
        assert thread is not None
        assert thread.assignee_id == leaving.sub

    # they delete their account; Core's scheduler job erases it when the window ends (at once
    # in the tests) and tells every product
    dsr_id = core.request_dsr(leaving, "delete")
    deleted = await h.deliver(
        app, "core.user.deleted", lambda e: e["data"].get("user_id") == leaving.sub
    )
    assert core.orgs["org_test"] in deleted["data"]["org_ids"]
    await h.deliver(
        app,
        "core.member.removed",
        lambda e: e["data"].get("user_id") == leaving.sub and e["data"].get("reason") == "erased",
    )
    await h.deliver(app, "core.dsr.requested", lambda e: e["data"]["dsr_id"] == dsr_id)

    async with system_session(app.state.sessionmaker) as session:
        assert await session.get(Application, applied["application_id"]) is None
        assert (
            await session.scalars(select(Applicant).where(Applicant.resana_user_id == leaving.sub))
        ).all() == []
        assert (
            await session.scalar(
                select(func.count())
                .select_from(StaffAssignment)
                .where(StaffAssignment.user_id == leaving.sub)
            )
            == 0
        )
        assert (
            await session.scalar(
                select(func.count()).select_from(SavedView).where(SavedView.owner_id == leaving.sub)
            )
            == 0
        )
        thread = await session.get(InboxThread, thread_id)
        assert thread is not None
        assert thread.assignee_id is None, "the thread is back in the branch's shared inbox"
        tombstone = await session.get(ErasedUser, leaving.sub)
        assert tombstone is not None
        assert tombstone.erased_at is not None
        counts = dict(tombstone.counts)
    assert counts["applicants"] == 1
    assert counts["applications"] == 1
    assert counts["staff_assignments"] == 1
    assert counts["saved_views"] == 1
    assert counts["threads_unassigned"] == 1

    # Core holds Fori's answer: counts, nothing personal
    answered = await core_dsr(database_urls[0], dsr_id)
    summary = answered["results"]["fori"]["summary"]
    assert summary == {"counts": counts}
    assert leaving.sub not in json.dumps(summary)
    # Fori's part is done; the request closes once every product that holds data has answered
    assert answered["results"]["fori"]["status"] == "completed"

    # replays and late requests bring nothing back
    assert await replay(app, created)
    assert await replay(app, deleted)
    async with system_session(app.state.sessionmaker) as session:
        assert (
            await session.scalars(
                select(ApplySession).where(
                    ApplySession.answers_partial["resana_user_id"].astext == leaving.sub
                )
            )
        ).all() == []
        again = await session.get(ErasedUser, leaving.sub)
        assert again is not None
        assert dict(again.counts) == counts, "erasing again finds nothing more"
    as_user("usr_admin")
    refused = await client.put(
        f"/v1/branches/{world['b']}/staff",
        json={"managers": [people.uid("usr_manager_b"), leaving.sub]},
    )
    assert refused.status_code == 422
    assert leaving.sub in refused.json()["users"]
    # a token issued before the erasure is still signed; Fori refuses it as Core does
    as_user("usr_leaving")
    assert (await client.get("/v1/inbox")).status_code == 401


async def test_a_closed_organisation_is_no_longer_served(
    app: Any, client: AsyncClient, as_user: Any, people: Any, h: Any
) -> None:
    core = people.core
    owner = await asyncio.to_thread(core.sign_up, "usr_closing", "کیوان صدری")
    org_id = await asyncio.to_thread(core.create_org, "org_closing", owner, "فروشگاه کوچه")
    await asyncio.to_thread(core.set_plan, core.people["usr_ops"], org_id, "fori-enterprise")
    await asyncio.to_thread(
        core.verify_company, owner, core.people["usr_ops"], org_id, "فروشگاه کوچه"
    )
    as_user("usr_closing", org=org_id)
    branch = await h.ok(
        await client.post(
            "/v1/branches",
            json={
                "code": "KCH-01",
                "name": "کوچه",
                "city": "تهران",
                "district": "ونک",
                "address_text": "ونک، کوچه‌ی دوم، پلاک ۳",
                "geo": {"lat": 35.75, "lng": 51.41},
            },
        ),
        201,
    )
    requisition = await h.ok(
        await client.post(
            "/v1/requisitions",
            json={
                "title": "انباردار",
                "description": "چیدمان و شمارش کالا در انبار فروشگاه.",
                "employment_type": "full_time",
                "pay": {
                    "min": 160_000_000,
                    "max": 190_000_000,
                    "period": "monthly",
                    "insurance": True,
                },
                "shifts": [
                    {
                        "key": "morning",
                        "name": "صبح",
                        "weekdays": [0, 1, 2, 3, 4, 5],
                        "start": "07:00",
                        "end": "15:00",
                    }
                ],
                "allocations": [{"branch_id": branch["id"], "headcount": 1}],
                "channels": ["resana", "qr"],
            },
            headers=h.key(),
        ),
        201,
    )
    opened = await h.ok(
        await client.post(f"/v1/requisitions/{requisition['id']}/open", headers=h.key())
    )
    opening_id, slug = opened["openings"][0]["id"], opened["openings"][0]["slug"]
    assert (await client.get(f"/v1/public/openings/{slug}")).status_code == 200
    published = await h.deliver(
        app, "core.job.published", lambda e: e["data"].get("external_id") == opening_id
    )
    job_id = published["data"]["job_id"]
    with core.browser() as board:
        assert board.get(f"/jobs/{job_id}").status_code == 200, "on Resana's board"

    # the owner closes the organisation: Core withdraws its jobs, then announces the closure
    await asyncio.to_thread(core.close_org, owner, org_id)
    withdrawn = await h.deliver(
        app, "core.job.closed", lambda e: e["data"].get("external_id") == opening_id
    )
    assert withdrawn["data"]["reason"] == "org_closed"
    with core.browser() as board:
        assert board.get(f"/jobs/{job_id}").status_code == 404, "off Resana's board"
    async with system_session(app.state.sessionmaker) as session:
        resana = await session.scalar(
            select(Publication).where(
                Publication.opening_id == opening_id, Publication.channel == "resana"
            )
        )
        assert resana is not None
        assert resana.status == "closed"
    closed = await h.deliver(app, "core.org.closed", lambda e: e["data"].get("org_id") == org_id)

    async with system_session(app.state.sessionmaker) as session:
        assert await session.get(ClosedOrg, org_id) is not None
        row = await session.get(Requisition, requisition["id"])
        assert row is not None
        assert row.status == "closed"
        channels = (
            await session.scalars(select(Publication).where(Publication.opening_id == opening_id))
        ).all()
        assert {p.channel: p.status for p in channels} == {"resana": "closed", "qr": "closed"}
        assert all(p.error is None for p in channels), "nothing Core refused along the way"
    # the console, agents and public links: not served any more
    assert (await client.get("/v1/requisitions")).status_code == 404
    assert (await client.get(f"/v1/public/openings/{slug}")).status_code == 404
    # a replay changes nothing
    assert await replay(app, closed)
    async with httpx.AsyncClient(base_url=core.platform_url, timeout=10) as http:
        gone = await http.get(
            f"/orgs/{org_id}",
            headers={"Authorization": f"Bearer {core.token(owner, 'openid profile')}"},
        )
    assert gone.status_code == 404, "Core answers 404 for it too"
