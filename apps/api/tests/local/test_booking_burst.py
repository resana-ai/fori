"""Set FORI_BOOKING_LOAD=500 to run the full eight-seat acceptance check."""

import asyncio
import json
import os
from collections import Counter
from collections.abc import Callable
from datetime import timedelta
from time import perf_counter
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi import Response as ServerResponse
from httpx import AsyncClient, Response
from sqlalchemy import select

from fori_api import clock
from fori_api.db import tenant_session
from fori_api.domain.tokens import hash_token
from fori_api.ids import new_id
from fori_api.models import Applicant, Application, Booking, Branch, Opening, Requisition, Slot
from fori_api.models.platform import ClosedOrg
from fori_api.models.work import RateCounter
from fori_api.ratelimit import LIMITS, PgLimiter
from fori_api.services import config, hold_queue, scheduling, tokens
from fori_api.services.common import cipher, phone_keys
from fori_api.services.hold_queue import HoldQueue

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


async def test_booking_settings_resolve_overrides_only_for_the_selected_branch(shop: Any) -> None:
    async with shop.session() as session:
        for scope, group, value in [
            ("", "scheduling", config.SchedulingSettings(booking_cutoff_hours=6)),
            (shop.branches["here"], "branch", config.BranchSettings(booking_cutoff_hours=0)),
            (shop.branches["far"], "branch", config.BranchSettings(booking_cutoff_hours=12)),
        ]:
            await config.write(
                session,
                tenant_id=shop.org,
                group=group,
                scope_id=scope,
                value=value,
                if_match='"0"',
                user_id="admin",
            )
        assert (await config.effective(session)).booking_cutoff_hours == 6
        for name, hours in [("here", 0), ("far", 12), ("near", 6)]:
            settings = await config.effective(session, shop.branches[name])
            assert settings.booking_cutoff_hours == hours
            assert settings.scheduling.hold_minutes == 10


async def test_eligible_alternatives_after_a_full_page_of_exclusions(shop: Any) -> None:
    branch = shop.branches["here"]
    start = clock.now() + timedelta(days=2)
    slots = [
        Slot(
            id=new_id("slt"),
            tenant_id=shop.org,
            branch_id=branch,
            kind="group_interview",
            starts_at=start + timedelta(hours=index),
            duration_min=50,
            capacity=1,
            effective_capacity=1,
            includes_night=index < 12,
        )
        for index in range(17)
    ]
    async with shop.session() as session:
        session.add_all(slots)
        await session.flush()
        matches = await scheduling.free_slots(
            session,
            branch_ids=[branch],
            young_worker=True,
            exclude=[slots[12].id, slots[13].id],
            limit=3,
        )
        assert [row["slot_id"] for row in matches] == [s.id for s in slots[14:]]
        assert (
            await scheduling.free_slots(session, branch_ids=[branch], young_worker=False, limit=0)
            == []
        )


async def seed(shop: Any, n: int, *, offset: int = 0) -> tuple[str, list[str]]:
    branch = shop.branches["here"]
    slot_id = new_id("slt")
    async with shop.session() as session:
        session.add(
            Slot(
                id=slot_id,
                tenant_id=shop.org,
                branch_id=branch,
                kind="group_interview",
                starts_at=clock.now() + timedelta(days=2),
                duration_min=60,
                capacity=8,
                effective_capacity=8,
            )
        )
        applications = []
        for index in range(offset, offset + n):
            phone = f"+9891200{index:05d}"
            digest, lookup = phone_keys(shop.org, phone)
            applicant = Applicant(
                id=new_id("apl"),
                tenant_id=shop.org,
                phone_hash=digest,
                phone_lookup=lookup,
                phone_enc=cipher().encrypt(shop.org, phone),
                name=f"Applicant {index}",
                legal_age_band="adult",
            )
            session.add(applicant)
            applications.append(
                Application(
                    id=new_id("app"),
                    tenant_id=shop.org,
                    applicant_id=applicant.id,
                    requisition_id=shop.requisition,
                    branch_prefs=[branch],
                    shift_availability=["morning"],
                    verdicts=[{"branch_id": branch, "result": "eligible"}],
                    status="eligible",
                )
            )
        await session.flush()
        session.add_all(applications)
        await session.flush()
        links = [await tokens.issue(session, row, "portal") for row in applications]
    return slot_id, links


async def test_eight_seats_and_expiring_holds(
    app: FastAPI, client: AsyncClient, shop: Any, key: Callable[[], dict[str, str]]
) -> None:
    count = int(os.getenv("FORI_BOOKING_LOAD", "16"))
    assert 9 <= count <= 500
    slot_id, links = await seed(shop, count)
    gate = asyncio.Barrier(count)
    elapsed = []

    async def hold(link: str) -> Response:
        return await client.post(
            f"/v1/public/applications/{link}/bookings",
            json={"slot_id": slot_id},
            headers=key(),
        )

    async def attempt(link: str) -> Response:
        await gate.wait()
        start = perf_counter()
        response = await hold(link)
        elapsed.append(perf_counter() - start)
        return response

    responses = await asyncio.gather(*(attempt(link) for link in links))
    statuses = Counter(r.status_code for r in responses)
    p95 = sorted(elapsed)[(95 * count - 1) // 100]
    print(f"{count} attempts {statuses}, ASGI p95 {p95:.3f} s")
    assert statuses == {200: 8, 409: count - 8}
    refused = [i for i, response in enumerate(responses) if response.status_code == 409]
    assert all(responses[i].json()["code"] == "slot_full" for i in refused)
    wins = [r.json() for r in responses if r.status_code == 200]
    assert len({win["hold_token"] for win in wins}) == 8
    async with shop.session() as session:
        holds = list(await session.scalars(select(Booking).where(Booking.slot_id == slot_id)))
        assert len(holds) == len({row.application_id for row in holds}) == 8
        assert all(row.status == "held" for row in holds)
        assert await scheduling.live_count(session, slot_id) == 8
        expiry = max(row.hold_expires_at for row in holds if row.hold_expires_at)

    clock.travel(expiry - clock.now() + timedelta(seconds=1))
    # No expiry job has run yet. Old holds must already be excluded at booking time.
    assert (await hold(links[refused[0]])).status_code == 200
    assert await scheduling.expire_holds(app.state.sessionmaker, app.state.platform) == 8
    async with shop.session() as session:
        assert await scheduling.live_count(session, slot_id) == 1
        slot = await session.get(Slot, slot_id)
        assert slot
        assert slot.booked_count == 1


async def test_full_slot_queue_refuses_only_matching_candidates(
    app: FastAPI, client: AsyncClient, shop: Any, key: Callable[[], dict[str, str]]
) -> None:
    slot_id, links = await seed(shop, 12)
    hashes = [hash_token(link) for link in links]
    branch = shop.branches["here"]
    alternatives = [
        Slot(
            id=new_id("slt"),
            tenant_id=shop.org,
            branch_id=branch,
            kind="group_interview",
            starts_at=clock.now() + timedelta(days=day),
            duration_min=50,
            capacity=1,
            effective_capacity=1,
            includes_night=day == 3,
        )
        for day in range(3, 7)
    ]
    async with shop.session() as session:
        slot = await session.get(Slot, slot_id)
        assert slot is not None
        slot.effective_capacity = 1
        slot.includes_night = True
        session.add_all(alternatives)
        people = [await tokens.resolve(session, link, ["portal"]) for link in links]
        people[2].applicant.legal_age_band = "young_worker"
        people[3].token.expires_at = clock.now()
        people[4].token.purpose = "waitlist"
        people[5].application.status = "withdrawn"
        people[6].application.verdicts = [{"branch_id": shop.branches["far"], "result": "eligible"}]
        people[7].applicant.anonymized_at = clock.now()
        people[8].application.verdicts = [
            {"branch_id": shop.branches[k], "result": "eligible"} for k in ("here", "near")
        ]
        await session.delete(people[9].token)

    async def hold(index: int, headers: dict[str, str]) -> Response:
        return await client.post(
            f"/v1/public/applications/{links[index]}/bookings",
            headers={**headers, "Accept-Language": "en" if index == 10 else "fa"},
            json={"slot_id": slot_id},
        )

    queue = app.state.hold_queue
    checks = [(slot_id, digest) for digest in hashes]
    assert await queue._check(checks) == [None] * len(links)
    winner = key()
    held = await hold(0, winner)
    assert held.status_code == 200
    decisions = await queue._check(checks)
    assert [i for i, refusal in enumerate(decisions) if refusal] == [1, 10, 11]
    assert all(refusal.slug == "slot-full" for refusal in decisions if refusal)
    assert [row["slot_id"] for row in decisions[1].extra["alternatives"]] == [
        slot.id for slot in alternatives[:3]
    ]
    assert decisions[1].extra["waitlist_available"]
    assert decisions[1] is not decisions[10]
    assert decisions[1].detail == decisions[10].detail == decisions[11].detail
    assert decisions[1].extra is not decisions[10].extra
    assert await queue._check([checks[3], checks[1]]) == [None, None]

    # Exercise the public endpoint with invalid, expired, anonymized and revoked
    # links in the same queue as active candidates. Only valid applicants see alternatives.
    app.state.hold_queue = HoldQueue(app.state.sessionmaker, width=1)
    failed_key = key()
    replies = await asyncio.gather(
        *(hold(i, failed_key if i == 1 else key()) for i in range(1, len(links))),
        hold(0, winner),
    )
    assert replies[-1].headers["idempotent-replayed"] == "true"
    assert replies[-1].json() == held.json()
    for index, response in enumerate(replies[:-1], 1):
        if index in {1, 8, 10, 11}:
            assert response.status_code == 409
            assert response.json()["code"] == "slot_full"
            assert len(response.json()["alternatives"]) == 3
            assert response.json()["instance"] == f"/v1/public/applications/{links[index]}/bookings"
            assert response.headers["ratelimit-limit"] == str(LIMITS["public_write"][0])
            assert int(response.headers["ratelimit-remaining"]) >= 0
            assert int(response.headers["ratelimit-reset"]) > 0
            if index == 10:
                assert response.json()["title"] == "This slot is full"
                assert response.json()["detail"].isascii()
            else:
                assert response.json()["title"] == "این وقت پر شد"
            continue
        assert response.status_code == {2: 422, 5: 409, 6: 422}.get(index, 404)
        assert "alternatives" not in response.json()
    async with shop.session() as session:
        slot = await session.get(Slot, slot_id)
        assert slot
        assert await scheduling.live_count(session, slot.id) == 1
        slot.starts_at = clock.now()
    assert await queue._check(checks) == [None] * len(links)
    async with shop.session() as session:
        slot = await session.get(Slot, slot_id)
        assert slot
        slot.starts_at = clock.now() + timedelta(days=2)
        slot.effective_capacity = 2
    assert (await hold(1, failed_key)).status_code == 200
    async with shop.session() as session:
        session.add(ClosedOrg(org_id=shop.org, closed_at=clock.now()))
    assert await queue._check(checks) == [None] * len(links)
    assert (await hold(10, key())).status_code == 404


@pytest.mark.parametrize("tenant_id", [None, ""])
async def test_missing_tenant_never_enables_a_grouped_reply(
    app: FastAPI, monkeypatch: pytest.MonkeyPatch, tenant_id: str | None
) -> None:
    # The real token column is NOT NULL. A malformed resolver result must
    # still leave all decisions to the individual request path.
    async def unbound(*_args: Any) -> SimpleNamespace:
        return SimpleNamespace(tenant_id=tenant_id)

    async def must_not_bind(*_args: Any) -> None:
        pytest.fail("cannot bind a shared read to a missing tenant")

    monkeypatch.setattr(hold_queue, "find_across_tenants", unbound)
    monkeypatch.setattr(hold_queue, "bind_tenant", must_not_bind)
    checks = [("slt_empty", hash_token(value)) for value in ("first", "second")]
    assert await app.state.hold_queue._check(checks) == [None, None]


async def test_simultaneous_portal_links_cannot_cross_organisations(
    app: FastAPI, client: AsyncClient, shop: Any, key: Callable[[], dict[str, str]]
) -> None:
    other = SimpleNamespace(
        org="org_remote",
        session=lambda: tenant_session(app.state.sessionmaker, "org_remote"),
        branches={"here": new_id("brn")},
        requisition=new_id("req"),
    )
    async with other.session() as session:
        session.add(
            Branch(
                id=other.branches["here"],
                tenant_id=other.org,
                code="OTHER",
                public_code="another",
                name="Separate branch",
                city="Qom",
                geo={"lat": 34.6, "lng": 50.9},
                address_text="Private address",
            )
        )
        session.add(
            Requisition(
                id=other.requisition,
                tenant_id=other.org,
                title="Separate role",
                status="open",
                employment_type="part_time",
                created_by="owner",
            )
        )
        await session.flush()
        session.add(
            Opening(
                id=new_id("opn"),
                tenant_id=other.org,
                branch_id=other.branches["here"],
                requisition_id=other.requisition,
                headcount=1,
                slug="unrelated",
                status="open",
            )
        )
    local, links = await seed(shop, 10)
    remote, foreign = await seed(other, 1)

    async def hold(token: str, slot: str) -> Response:
        return await client.post(
            f"/v1/public/applications/{token}/bookings", json={"slot_id": slot}, headers=key()
        )

    app.state.hold_queue = HoldQueue(app.state.sessionmaker, width=1)
    async with shop.session() as session:
        row = await session.get(Slot, local)
        assert row
        row.effective_capacity = 1
    assert (await hold(links[0], local)).status_code == 200
    answers = await asyncio.gather(
        *(hold(token, local) for token in links[1:]), hold(foreign[0], local)
    )
    assert all(response.json()["code"] == "slot_full" for response in answers[:-1])
    assert answers[-1].status_code == 404
    assert "alternatives" not in answers[-1].json()
    assert (await hold(foreign[0], remote)).status_code == 200
    assert (await hold(links[-1], remote)).status_code == 404
    async with shop.session() as session:
        opening = await session.scalar(
            select(Opening).where(
                Opening.requisition_id == shop.requisition,
                Opening.branch_id == shop.branches["here"],
            )
        )
        assert opening
        opening.suspended = True
    rejected = await asyncio.gather(*(hold(token, local) for token in links[1:]))
    assert all(response.status_code == 410 for response in rejected)
    assert all("alternatives" not in response.json() for response in rejected)


async def test_limiter_counts_each_link_without_storing_the_bearer(
    app: FastAPI,
    client: AsyncClient,
    shop: Any,
    key: Callable[[], dict[str, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    slot_id, links = await seed(shop, 2)
    app.state.limiter = PgLimiter(app.state.sessionmaker)
    monkeypatch.setitem(LIMITS, "public_write", (1, 86400))

    async def post(link: str) -> Response:
        return await client.post(
            f"/v1/public/applications/{link}/bookings", headers=key(), json={"slot_id": slot_id}
        )

    first, second, other = await asyncio.gather(post(links[0]), post(links[0]), post(links[1]))
    assert sorted([first.status_code, second.status_code]) == [200, 429]
    assert other.status_code == 200
    assert other.headers["ratelimit-remaining"] == "0"
    async with shop.session() as session:
        counters = list(await session.scalars(select(RateCounter)))
        assert {row.key for row in counters} == {
            f"public_write:token:{hash_token(link)}" for link in links
        }
        assert sorted(row.count for row in counters) == [1, 2]
        assert await scheduling.live_count(session, slot_id) == 2


async def test_combined_holds_commit_receipts_with_their_own_link(app: FastAPI, shop: Any) -> None:
    from fori_api.idempotency import BookingClaim

    slot, links = await seed(shop, 5)
    queue = app.state.hold_queue
    store = app.state.idempotency.bookings
    claims = [BookingClaim(new_id("clm"), f"fp{i}", new_id("req")) for i in range(6)]
    for claim in claims:
        assert await store.reserve(claim.key, claim.fingerprint, claim.claim) is None
    async with shop.session() as session:
        first = await tokens.resolve(session, links[1], ["portal"])
        second = await tokens.resolve(session, links[2], ["portal"])
        alias = await tokens.issue(session, first.application, "portal")
        second.token.expires_at = clock.now()
    # Duplicate links, different links to one candidate and an expired link must
    # retain the ordinary, per-applicant checks. Only the distinct candidate with a claim wins.
    ordered = [links[0], links[0], links[1], alias, links[2], links[3]]
    results = await asyncio.gather(
        *(queue.attempt(slot, link, claim) for link, claim in zip(ordered, claims, strict=True)),
        queue.attempt(slot, links[4], None),
    )
    assert results[:5] == [None] * 5
    assert results[6] is None
    assert results[5].status_code == 200
    success = json.loads(results[5].body)
    assert success["status"] == "held"
    assert success["slot"]["slot_id"] == slot
    async with shop.session() as session:
        assert await scheduling.live_count(session, slot) == 1
        person = await tokens.resolve(session, links[3], ["portal"])
        actual = await scheduling.find_hold(session, person.application, success["hold_token"])
        assert actual.slot_id == slot
    for i, claim in enumerate(claims):
        record = await store.reserve(claim.key, claim.fingerprint, "another")
        assert record["fingerprint"] == claim.fingerprint
        if i == 5:
            assert record["status"] == 200
            assert record["body"].encode("latin-1") == results[i].body
        else:
            assert "body" not in record
            await store.release(claim.key, claim.claim)


async def test_combined_hold_rolls_back_on_lost_receipt(app: FastAPI, shop: Any) -> None:
    from fori_api.idempotency import BookingClaim

    slot, links = await seed(shop, 2)
    queue = app.state.hold_queue
    store = app.state.idempotency.bookings
    a, b = (BookingClaim(new_id("clm"), f"fp{i}", new_id("req")) for i in range(2))
    for item in (a, b):
        assert await store.reserve(item.key, item.fingerprint, item.claim) is None
    await store.release(b.key, b.claim)
    assert await store.reserve(b.key, b.fingerprint, "replacement") is None
    results = await asyncio.gather(
        queue.attempt(slot, links[0], a),
        queue.attempt(slot, links[1], b),
        return_exceptions=True,
    )
    assert all(isinstance(r, RuntimeError) for r in results)
    async with shop.session() as session:
        assert await scheduling.live_count(session, slot) == 0
    for item, expected in ((a, a.claim), (b, "replacement")):
        record = await store.reserve(item.key, item.fingerprint, "retry")
        assert record["claim"] == expected
        assert "body" not in record
        await store.release(item.key, expected)


async def test_full_queue_releases_refusals_before_it_returns(app: FastAPI, shop: Any) -> None:
    from fori_api.idempotency import BookingClaim

    slot_id, links = await seed(shop, 4)
    async with shop.session() as session:
        slot = await session.get(Slot, slot_id)
        assert slot is not None
        slot.effective_capacity = 1
    store = app.state.idempotency.bookings
    claims = [BookingClaim(new_id("clm"), f"fp{i}", new_id("req")) for i in range(4)]
    for item in claims:
        assert await store.reserve(item.key, item.fingerprint, item.claim) is None
    results = await asyncio.gather(
        *(
            app.state.hold_queue.attempt(slot_id, link, item)
            for link, item in zip(links, claims, strict=True)
        )
    )
    for i, (item, result) in enumerate(zip(claims, results, strict=True)):
        assert item.settled
        retry = await store.reserve(item.key, item.fingerprint, "retry")
        if i == 0:
            assert result.status_code == retry["status"] == 200
            assert bytes(result.body) == retry["body"].encode("latin-1")
        else:
            assert result.slug == "slot-full"
            assert retry is None
            await store.release(item.key, "retry")


async def test_separate_slots_settle_independently_on_lost_receipt(app: FastAPI, shop: Any) -> None:
    from fori_api.idempotency import BookingClaim

    first_slot, first_links = await seed(shop, 2)
    clock.travel(timedelta(hours=1))
    second_slot, second_links = await seed(shop, 2, offset=2)
    queue = HoldQueue(app.state.sessionmaker, width=2)
    store = app.state.idempotency.bookings
    claims = [BookingClaim(new_id("clm"), f"fp{i}", new_id("req")) for i in range(4)]
    for claim in claims:
        assert await store.reserve(claim.key, claim.fingerprint, claim.claim) is None
    lost = claims[-1]
    await store.release(lost.key, lost.claim)
    assert await store.reserve(lost.key, lost.fingerprint, "replacement") is None

    results = await asyncio.gather(
        queue.attempt(first_slot, first_links[0], claims[0]),
        queue.attempt(first_slot, first_links[1], claims[1]),
        queue.attempt(second_slot, second_links[0], claims[2]),
        queue.attempt(second_slot, second_links[1], claims[3]),
        return_exceptions=True,
    )
    async with shop.session() as session:
        assert await scheduling.live_count(session, first_slot) == 2
        assert await scheduling.live_count(session, second_slot) == 0
    assert all(isinstance(item, RuntimeError) for item in results[2:])
    for index, claim in enumerate(claims):
        record = await store.reserve(claim.key, claim.fingerprint, "check")
        assert record is not None
        if index < 2:
            result = results[index]
            assert isinstance(result, ServerResponse)
            assert record["status"] == result.status_code == 200
            assert record["body"].encode("latin-1") == bytes(result.body)
            assert claim.settled
        else:
            assert not claim.settled
            assert "body" not in record
            assert record["claim"] == ("replacement" if index == 3 else claim.claim)
            await store.release(claim.key, record["claim"])


async def test_single_first_hold_commits_the_owning_receipt(app: FastAPI, shop: Any) -> None:
    from fori_api.idempotency import BookingClaim

    slot_id, links = await seed(shop, 1)
    store = app.state.idempotency.bookings
    claim = BookingClaim(new_id("clm"), "fingerprint", new_id("req"))
    assert await store.reserve(claim.key, claim.fingerprint, claim.claim) is None
    result = await app.state.hold_queue.attempt(slot_id, links[0], claim)
    assert isinstance(result, ServerResponse)
    assert claim.settled
    replay = await store.reserve(claim.key, claim.fingerprint, "retry")
    assert replay is not None
    assert replay["status"] == result.status_code == 200
    assert replay["body"].encode("latin-1") == bytes(result.body)
    async with shop.session() as session:
        assert await scheduling.live_count(session, slot_id) == 1
