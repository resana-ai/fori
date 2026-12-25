"""Requests that fuzzing the running stack with Schemathesis (CI's e2e job) found ending in a 500 or
an answer its client could not use, each pinned down here: text PostgreSQL cannot store, far-off
dates and clock times, huge numbers, web addresses without a host, null in a partial update, a save
that arrives while the previous one still commits and a QR code that is not ASCII."""

import asyncio
from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import func, select, text

from fori_api import clock
from fori_api.db import tenant_session
from fori_api.ids import new_id
from fori_api.models.candidates import ReferralInvite
from fori_api.models.decisions import Note
from fori_api.models.org import UserPreference
from fori_api.models.work import OfflineOp

pytestmark = [pytest.mark.integration, pytest.mark.anyio]
AsUser = Callable[..., Any]
OPS = frozenset({"fori.ops:write"})
JSON = {"Content-Type": "application/json"}


def _issues(response: Response) -> list[tuple[list[str | int], str]]:
    assert response.status_code == 422, response.text
    assert response.headers["content-type"] == "application/problem+json"
    return [(issue["loc"], issue["type"]) for issue in response.json()["errors"]]


async def _etag(client: AsyncClient, path: str) -> dict[str, str]:
    return {"If-Match": (await client.get(path)).headers["etag"]}


async def test_text_postgres_cannot_store_is_refused(
    client: AsyncClient, world: dict[str, Any], h: Any
) -> None:
    # a text column, a JSONB key and a query parameter: each failed inside PostgreSQL
    region = await client.post(
        "/v1/regions", json={"name": "شمال\x00", "manager_user_ids": []}, headers=h.key()
    )
    assert _issues(region) == [(["body", "name"], "null_character")]
    preferences = await client.put(
        "/v1/me/preferences", content='{"notifications": {"\\ud83d": ["push"]}}', headers=JSON
    )
    assert _issues(preferences) == [(["body", "notifications", "\\ud83d"], "unpaired_surrogate")]
    assert _issues(await client.get("/v1/branches", params={"q": "صا\x00"})) == [
        (["query", "q"], "null_character")
    ]
    assert len(await h.ok(await client.get("/v1/regions"))) == 1


async def test_dates_and_clock_times_outside_the_calendar_are_invalid_input(
    client: AsyncClient, as_user: AsUser, world: dict[str, Any], h: Any
) -> None:
    for report in ("funnel", "no-show", "rules-impact", "time-to-hire"):
        far = await client.get(f"/v1/reports/{report}", params={"from": "0001-01-01"})
        assert _issues(far) == [(["query", "from"], "date_out_of_range")], report
        late = await client.get(f"/v1/reports/{report}", params={"to": "9999-12-31"})
        assert _issues(late) == [(["query", "to"], "date_out_of_range")], report
    assert (await client.get("/v1/reports/funnel", params={"to": "2100-12-31"})).status_code == 200
    slot = {
        "branch_id": world["a"],
        "starts_at": "0001-01-01T10:00:00+03:30",
        "duration_min": 60,
        "capacity": 4,
    }
    assert _issues(await client.post("/v1/slots", json=slot, headers=h.key())) == [
        (["body", "starts_at"], "date_out_of_range")
    ]
    naive = {**slot, "starts_at": "2026-11-03T10:00:00"}  # compared with aware times
    assert _issues(await client.post("/v1/slots", json=naive, headers=h.key())) == [
        (["body", "starts_at"], "timezone_aware")
    ]
    closures = f"/v1/branches/{world['a']}/closures"
    assert _issues(await client.post(closures, json={"day": "9999-12-31"}, headers=h.key())) == [
        (["body", "day"], "date_out_of_range")
    ]
    # a full closure keeps the hours it was sent with, so they must be real ones too
    hours = await client.post(closures, json={"day": "2026-11-05", "start": "54:21"})
    assert _issues(hours) == [(["body", "start"], "value_error")]
    queued = {"idempotency_key": "note-0001", "op": "note", "client_at": "0001-01-01T00:00+03:30"}
    sync = await client.post("/v1/offline-sync", json={"device_id": "phone-1", "items": [queued]})
    assert _issues(sync) == [(["body", "items", 0, "client_at"], "date_out_of_range")]
    as_user("usr_ops", org=None, scopes=OPS)
    holidays = {"version": "1405-local", "days": [{"date": "2026-13-45", "name": "تعطیلی محلی"}]}
    assert _issues(await client.put("/v1/ops/holidays/1405", json=holidays, headers=h.key())) == [
        (["body", "days", 0, "date"], "date_from_datetime_parsing")
    ]
    legal = {"version": "legal-1405-b", "jalali_year": 1405, "night_start": "29:00"}
    assert _issues(
        await client.put("/v1/ops/legal-config", json={**legal, "min_wage": {}}, headers=h.key())
    ) == [(["body", "night_start"], "value_error")]


async def test_numbers_beyond_their_columns_are_invalid_input(
    client: AsyncClient, as_user: AsUser, world: dict[str, Any], h: Any
) -> None:
    trial = {"kind": "trial_shift", "weekdays": [0], "start": "08:00", "duration_min": 480}
    templates = await client.put(
        f"/v1/branches/{world['a']}/capacity-templates",
        json={"items": [{**trial, "capacity": 3, "trial_pay": 10**20}]},
    )
    assert _issues(templates) == [(["body", "items", 0, "trial_pay"], "less_than_equal")]
    slot = {
        "branch_id": world["a"],
        "kind": "trial_shift",
        "starts_at": "2026-11-03T08:00:00+03:30",
        "duration_min": 480,
        "capacity": 3,
        "trial_pay": 2**63,
    }
    assert _issues(await client.post("/v1/slots", json=slot, headers=h.key())) == [
        (["body", "trial_pay"], "less_than_equal")
    ]
    opening = await h.ok(await client.get(f"/v1/openings/{world['openings'][world['a']]}"))
    cost = await client.patch(
        f"/v1/publications/{opening['publications'][0]['id']}", json={"declared_cost": 2**63}
    )
    assert _issues(cost) == [(["body", "declared_cost"], "less_than_equal")]
    as_user("usr_ops", org=None, scopes=OPS)
    assert _issues(await client.get(f"/v1/ops/holidays/{2**31}")) == [
        (["path", "year"], "less_than_equal")
    ]
    assert (await client.get("/v1/ops/holidays/1405")).status_code == 200


async def test_web_addresses_need_a_host_that_parses(
    client: AsyncClient, world: dict[str, Any], h: Any
) -> None:
    # an unbalanced bracket, a host that is no address and a slash that NFKC makes of "／": each
    # was stored, then broke whatever split the address again (a page's link, the fuzzer itself)
    path = f"/v1/branches/{world['a']}"
    for url in ("http://[::1", "https://[maps]/q", "https://maps.example／q"):
        broken = await client.patch(path, json={"map_url": url}, headers=await _etag(client, path))
        assert _issues(broken) == [(["body", "map_url"], "url_parsing")], url
    for url in ("geo:35.7172,51.3341", "https://maps.example.com/?q=35.7172,51.3341"):
        moved = await client.patch(path, json={"map_url": url}, headers=await _etag(client, path))
        assert (await h.ok(moved))["map_url"] == url
    hook = {"url": "https://[hooks.example.com/fori", "events": ["fori.application.created"]}
    assert _issues(await client.post("/v1/webhooks", json=hook, headers=h.key())) == [
        (["body", "url"], "url_parsing")
    ]
    opening = await h.ok(await client.get(f"/v1/openings/{world['openings'][world['a']]}"))
    posted = await client.patch(
        f"/v1/publications/{opening['publications'][0]['id']}",
        json={"external_url": "https://divar.example]/v/1"},
    )
    assert _issues(posted) == [(["body", "external_url"], "url_parsing")]


async def test_null_in_a_partial_update_clears_only_what_may_be_empty(
    client: AsyncClient, world: dict[str, Any], h: Any
) -> None:
    path = f"/v1/branches/{world['a']}"
    emptied = await client.patch(
        path,
        json={"code": None, "name": None, "address_text": None},
        headers=await _etag(client, path),
    )
    assert _issues(emptied) == [
        (["body", "code"], "not_null"),
        (["body", "name"], "not_null"),
        (["body", "address_text"], "not_null"),
    ]
    cleared = await client.patch(
        path, json={"city": None, "geo": None}, headers=await _etag(client, path)
    )
    branch = await h.ok(cleared)
    assert (branch["city"], branch["geo"], branch["name"]) == (None, None, "صادقیه")
    template = await h.ok(
        await client.post(
            "/v1/offer-templates",
            json={"name": "قرارداد پاره‌وقت", "contract_type": "part_time"},
            headers=h.key(),
        ),
        201,
    )
    nulls = await client.patch(
        f"/v1/offer-templates/{template['id']}",
        json={"body": None, "is_default": None},
        headers={"If-Match": f'"{template["version"]}"'},
    )
    assert _issues(nulls) == [(["body", "body"], "not_null"), (["body", "is_default"], "not_null")]


async def _while_uncommitted(app: Any, row: Any, request: Awaitable[Response]) -> Response:
    """Send ``request`` while ``row`` is saved but not committed, as it is between a request's
    answer and its commit (FastAPI ends the session after sending), and commit once it waits."""
    async with tenant_session(app.state.sessionmaker, row.tenant_id) as earlier:
        earlier.add(row)
        await earlier.flush()
        sent = asyncio.ensure_future(request)
        for _ in range(250):
            async with app.state.sessionmaker() as probe:
                if await probe.scalar(text("SELECT count(*) FROM pg_locks WHERE NOT granted")):
                    break
            await asyncio.sleep(0.02)
        else:
            raise AssertionError(f"never waited for the earlier save: {(await sent).text}")
    return await sent


async def test_preferences_saved_while_the_last_save_commits_update_it(
    people: Any, app: Any, client: AsyncClient, h: Any
) -> None:
    earlier = UserPreference(
        id=new_id("upf"),
        tenant_id=people.org("org_test"),
        user_id=people.uid("usr_admin"),
        notifications={},
    )
    body = {"notifications": {"inbox": ["email"]}}
    saved = await _while_uncommitted(app, earlier, client.put("/v1/me/preferences", json=body))
    assert saved.status_code == 200, saved.text
    assert (await h.ok(await client.get("/v1/me/preferences")))["notifications"] == {
        "inbox": ["email"]
    }


async def test_a_referral_ref_names_one_invitation(
    people: Any, app: Any, client: AsyncClient, world: dict[str, Any]
) -> None:
    def invite(tenant: str, ref: str) -> ReferralInvite:
        return ReferralInvite(
            id=new_id("rfi"),
            tenant_id=tenant,
            requisition_id=world["requisition_id"],
            referral_ref=ref,
            tracking_code=ref[-8:],
            expires_at=clock.now() + timedelta(days=14),
        )

    earlier = invite(people.org("org_test"), "moaref-ref-1001")
    body = {"requisition_id": world["requisition_id"], "referral_ref": "moaref-ref-1001"}
    again = await _while_uncommitted(app, earlier, client.post("/v1/referrals", json=body))
    assert again.status_code == 201, again.text
    assert again.json()["id"] == earlier.id
    # the reference is unique across organisations, though another one's invitation is not visible
    async with tenant_session(app.state.sessionmaker, people.org("org_other")) as session:
        session.add(invite(people.org("org_other"), "moaref-ref-2002"))
    taken = await client.post("/v1/referrals", json={**body, "referral_ref": "moaref-ref-2002"})
    assert taken.status_code == 409, taken.text
    assert taken.json()["code"] == "conflict"


async def test_an_offline_queue_sent_again_while_the_first_commits_is_not_applied_twice(
    people: Any, app: Any, client: AsyncClient, world: dict[str, Any], h: Any
) -> None:
    applied = await h.apply_to(client, world)
    item = {
        "idempotency_key": "note-0001",
        "op": "note",
        "client_at": "2026-11-01T09:00:00+03:30",
        "application_id": applied["application_id"],
        "note": "تلفنی خبر داد که دیرتر می‌رسد",
    }
    earlier = OfflineOp(
        id=new_id("oop"),
        tenant_id=people.org("org_test"),
        idempotency_key="note-0001",
        device_id="phone-sdg-1",
        user_id=people.uid("usr_admin"),
        op="note",
        client_at=clock.now(),
        result="applied",
    )
    body = {"device_id": "phone-sdg-1", "items": [item]}
    again = await _while_uncommitted(app, earlier, client.post("/v1/offline-sync", json=body))
    assert (await h.ok(again))["results"][0]["result"] == "duplicate"
    async with tenant_session(app.state.sessionmaker, people.org("org_test")) as session:
        assert await session.scalar(select(func.count()).select_from(Note)) == 0


async def test_a_qr_code_that_is_not_ascii_is_just_not_a_booking(
    client: AsyncClient, world: dict[str, Any], h: Any
) -> None:
    slots = await h.ok(await client.get("/v1/slots", params={"branch_id": world["a"]}))
    scanned = await client.post(
        f"/v1/slots/{slots[0]['id']}/check-in", json={"qr_token": "۱۲۳.ابپ"}, headers=h.key()
    )
    assert scanned.status_code == 404, scanned.text
    assert scanned.json()["code"] == "not_found"
