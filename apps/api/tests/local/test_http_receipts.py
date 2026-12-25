"""Retries at the HTTP boundary, including a lost Redis reservation."""

import asyncio
import os
from collections.abc import AsyncIterator
from datetime import timedelta
from typing import cast
from uuid import uuid4

import httpx
import pytest
from fastapi import APIRouter, Depends, FastAPI
from redis.asyncio import Redis

from fori_api import clock
from fori_api.idempotency import IdempotentRoute, PgStore, RedisStore
from fori_api.ratelimit import PgLimiter, RedisLimiter

pytestmark = pytest.mark.anyio


async def test_lost_reservation_does_not_authorize_the_second_caller() -> None:
    class Released:
        async def set(self, *_: object, **__: object) -> bool:
            return False

        async def get(self, *_: object) -> None:
            return None

    existing = await RedisStore(cast(Redis, Released())).reserve("key", "first", "request")
    assert existing == {"fingerprint": "first", "status": "__pending__"}


async def test_expired_handler_cannot_change_another_requests_receipt(app: FastAPI) -> None:
    store = PgStore(app.state.sessionmaker)
    key = str(uuid4())
    assert await store.reserve(key, "same", "old") is None
    delta = timedelta(hours=25)
    clock.travel(delta)
    try:
        claims = [f"claim-{i}" for i in range(8)]
        results = await asyncio.gather(*(store.reserve(key, "same", value) for value in claims))
        assert results.count(None) == 1
        winner = claims[results.index(None)]
        await store.complete(key, "old", {"fingerprint": "same", "status": 200})
        await store.release(key, "old")
        pending = await store.reserve(key, "same", "third")
        assert pending is not None
        assert pending["claim"] == winner
        receipt = {"fingerprint": "same", "status": 201}
        await store.complete(key, winner, receipt)
        await store.release(key, winner)
        assert await store.reserve(key, "same", "fourth") == receipt
    finally:
        clock.travel(-delta)


async def test_http_retry(app: FastAPI, client: httpx.AsyncClient) -> None:
    await check_receipts(app, client)


async def test_failed_commit_cannot_leave_a_success_receipt(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    attempts: list[str] = []

    async def commit() -> AsyncIterator[None]:
        yield
        if len(attempts) == 1:
            raise RuntimeError("transaction failed")

    router = APIRouter(route_class=IdempotentRoute)

    @router.post("/v1/_commit", dependencies=[Depends(commit, scope="function")])
    async def change() -> dict[str, int]:
        attempts.append("write")
        return {"attempt": len(attempts)}

    app.include_router(router)
    headers = {"Idempotency-Key": str(uuid4())}
    with pytest.raises(RuntimeError, match="transaction failed"):
        await client.post("/v1/_commit", headers=headers)
    retried = await client.post("/v1/_commit", headers=headers)
    assert retried.json() == {"attempt": 2}
    replayed = await client.post("/v1/_commit", headers=headers)
    assert replayed.headers["idempotent-replayed"] == "true"
    assert replayed.json() == retried.json()


async def test_http_retry_on_valkey(app: FastAPI, client: httpx.AsyncClient) -> None:
    port = os.environ.get("FORI_TEST_VALKEY_PORT")
    if not port:
        pytest.skip("Requires a disposable Valkey instance on loopback")
    async with Redis(host="127.0.0.1", port=int(port)) as redis:
        store = RedisStore(redis)
        key = str(uuid4())
        assert await store.reserve(key, "same", "old") is None
        await redis.delete(f"idem:{key}")
        assert await store.reserve(key, "same", "new") is None
        await store.release(key, "old")
        await store.complete(key, "old", {"fingerprint": "same", "status": 200})
        pending = await store.reserve(key, "same", "third")
        assert pending is not None
        assert pending["claim"] == "new"
        app.state.idempotency = store
        await check_receipts(app, client)


async def check_receipts(app: FastAPI, client: httpx.AsyncClient) -> None:
    router = APIRouter(route_class=IdempotentRoute)
    entered, finish = asyncio.Event(), asyncio.Event()
    writes: list[str] = []

    @router.post("/v1/_receipt", status_code=201)
    async def create(note: dict[str, str], recipient: str) -> dict[str, str]:
        writes.append(recipient)
        entered.set()
        await finish.wait()
        return note

    app.include_router(router)
    headers = {"Idempotency-Key": str(uuid4())}
    path = "/v1/_receipt?recipient=one"
    assert (await client.post(path, headers=headers)).status_code == 422

    async def send(url: str = path) -> httpx.Response:
        return await client.post(url, headers=headers, json={"note": "درخواست"})

    first = asyncio.create_task(send())
    try:
        await asyncio.wait_for(entered.wait(), timeout=10)
        assert (await send()).status_code == 409
        assert (await send("/v1/_receipt?recipient=two")).status_code == 422
    finally:
        finish.set()
    response = await first
    replay = await send()
    assert response.status_code == replay.status_code == 201
    assert response.json() == replay.json()
    assert replay.headers["idempotent-replayed"] == "true"
    assert writes == ["one"]


async def test_grouped_booking_receipts_preserve_ownership(app: FastAPI) -> None:
    store = app.state.idempotency.bookings
    key = str(uuid4())
    old_key = str(uuid4())
    assert await store.reserve(old_key, "original", "handler1") is None
    delta = timedelta(hours=25)
    clock.travel(delta)
    try:
        first, other, expired, pending = await asyncio.gather(
            store.reserve(key, "first", "winner"),
            store.reserve(key, "other", "wrong"),
            store.reserve(old_key, "new", "handler2"),
            store.reserve(old_key, "original", "handler1"),
        )
        assert first is None
        assert expired is None
        assert other["fingerprint"] == "first"
        assert other["claim"] == "winner"
        assert pending["fingerprint"] == "new"
        assert pending["claim"] == "handler2"
        done = {"fingerprint": "new", "status": 200}
        await store.complete(old_key, "handler2", done)
        await asyncio.gather(store.release(old_key, "handler1"), store.release(key, "wrong"))
        receipt, still_pending = await asyncio.gather(
            store.reserve(old_key, "new", "retry"),
            store.reserve(key, "first", "retry"),
        )
        assert receipt == done
        assert still_pending["claim"] == "winner"
        await asyncio.gather(store.release(key, "winner"), store.release(old_key, "handler2"))
        assert await store.reserve(key, "retry", "third") is None
        assert await store.reserve(old_key, "new", "third") == done
    finally:
        clock.travel(-delta)


async def test_cancelled_claim_is_released_without_interrupting_peer(app: FastAPI) -> None:
    store = app.state.idempotency.bookings
    key, other = str(uuid4()), str(uuid4())
    attempt = asyncio.create_task(store.reserve(key, "body", "disconnect"))
    peer = asyncio.create_task(store.reserve(other, "other", "peer"))
    await asyncio.sleep(0)
    attempt.cancel()
    with pytest.raises(asyncio.CancelledError):
        await attempt
    assert await peer is None
    assert await store.reserve(key, "body", "retry") is None
    existing = await store.reserve(other, "other", "retry")
    assert existing["claim"] == "peer"


async def test_burst_uses_one_valkey_connection_for_distinct_token_counters() -> None:
    port = os.environ.get("FORI_TEST_VALKEY_PORT")
    if not port:
        pytest.skip("Requires a disposable Valkey instance on loopback")
    async with Redis(host="127.0.0.1", port=int(port), max_connections=1) as redis:
        limiter = RedisLimiter(redis)
        first = f"public_write:token:{uuid4()}"
        second = f"public_write:token:{uuid4()}"
        counts = await asyncio.gather(
            *(limiter.hit(first if i % 2 else second, 3600) for i in range(500))
        )
        assert counts[::2] == list(range(1, 251))
        assert counts[1::2] == list(range(1, 251))
        for token in [first, second]:
            keys = [key async for key in redis.scan_iter(match=f"rl:{token}:*")]
            assert len(keys) == 1
            assert 0 < await redis.ttl(keys[0]) <= 3605
            await redis.delete(keys[0])


async def test_one_server_call_counts_all_links_without_extending_their_lifetime() -> None:
    port = os.environ.get("FORI_TEST_VALKEY_PORT")
    if not port:
        pytest.skip("Requires a disposable Valkey instance on loopback")
    async with Redis(host="127.0.0.1", port=int(port), max_connections=1) as redis:
        limiter = RedisLimiter(redis)
        first, second = (f"rl:public_write:token:{uuid4()}" for _ in range(2))
        try:
            await redis.set(first, 40, ex=45)
            previous = await redis.info("commandstats")
            counts = await limiter._increment_tokens([(first, 900), (second, 60), (first, 900)])
            assert counts == [41, 1, 42]
            assert 0 < await redis.ttl(first) <= 45
            assert 0 < await redis.ttl(second) <= 65
            current = await redis.info("commandstats")
            before = previous.get("cmdstat_eval", {}).get("calls", 0)
            assert current.get("cmdstat_eval", {}).get("calls", 0) == before + 1
        finally:
            await redis.delete(first, second)


async def test_postgres_bursts_count_past_the_existing_value_across_workers(app: FastAPI) -> None:
    workers = [PgLimiter(app.state.sessionmaker) for _ in range(2)]
    first = f"public_write:token:{uuid4()}"
    second = f"public_write:token:{uuid4()}"
    assert await workers[0].hit(first, 86400) == 1
    counts = await asyncio.gather(
        *(workers[(i // 2) % 2].hit(first if i % 2 else second, 86400) for i in range(500))
    )
    assert sorted(counts[::2]) == list(range(1, 251))
    assert sorted(counts[1::2]) == list(range(2, 252))
