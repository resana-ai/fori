"""``Idempotency-Key`` on effectful POSTs (README §7, handbook §6.5).

The key is scoped to the caller (org + subject), kept 24 h with a hash of the request body:
the same request returns the stored response; the same key with a different body is ``422
idempotency-key-reused``; a concurrent duplicate gets ``409 idempotency-in-progress``. A refused
request (a problem, invalid input, a 5xx) stores nothing, so it can be corrected and sent again.
PostgreSQL (``idempotency_records``) owns the receipt for its entire lifetime.
"""

import asyncio
import hashlib
import json
import secrets
from collections.abc import Callable, Coroutine
from contextlib import AsyncExitStack
from dataclasses import dataclass
from datetime import timedelta
from types import TracebackType
from typing import Any, Protocol

from fastapi import Request, Response
from fastapi.routing import APIRoute
from redis.asyncio import Redis
from sqlalchemy import delete, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from fori_api import clock
from fori_api.batch import Batch
from fori_api.db import SessionMaker
from fori_api.errors import problem_response
from fori_api.models.platform import IdempotencyRecord

TTL_SECONDS = 24 * 3600
_PENDING = "__pending__"


class IdempotencyStore(Protocol):
    async def reserve(self, key: str, fingerprint: str, claim: str) -> dict[str, Any] | None: ...
    async def complete(self, key: str, claim: str, record: dict[str, Any]) -> None: ...
    async def release(self, key: str, claim: str) -> None: ...


class PgStore:
    """Keys in PostgreSQL, outside the request transaction (a failed request releases its key)."""

    def __init__(self, sessionmaker: SessionMaker) -> None:
        self._sessionmaker = sessionmaker
        self.bookings = BookingReceipts(self)

    async def reserve(self, key: str, fingerprint: str, claim: str) -> dict[str, Any] | None:
        now = clock.now()
        pending = {"fingerprint": fingerprint, "status": _PENDING, "claim": claim}
        async with self._sessionmaker() as session, session.begin():
            # Claim a new or expired key atomically. An in-flight request keeps its
            # fingerprint and receipt even if another worker is racing to reserve it.
            inserted = await session.scalar(
                text(
                    "INSERT INTO idempotency_records (key, fingerprint, record, expires_at) "
                    "VALUES (:k, :f, CAST(:r AS jsonb), :e) ON CONFLICT (key) DO UPDATE SET "
                    "fingerprint = EXCLUDED.fingerprint, record = EXCLUDED.record, "
                    "expires_at = EXCLUDED.expires_at WHERE idempotency_records.expires_at <= :now "
                    "RETURNING key"
                ),
                {
                    "k": key,
                    "f": fingerprint,
                    "r": json.dumps(pending),
                    "e": now + timedelta(seconds=TTL_SECONDS),
                    "now": now,
                },
            )
            if inserted is not None:
                return None
            row = await session.get(IdempotencyRecord, key)
            return dict(row.record) if row is not None else pending

    async def complete(self, key: str, claim: str, record: dict[str, Any]) -> None:
        async with self._sessionmaker() as session, session.begin():
            await session.execute(
                update(IdempotencyRecord)
                .where(
                    IdempotencyRecord.key == key,
                    IdempotencyRecord.record["claim"].as_string() == claim,
                )
                .values(record=record)
            )

    async def release(self, key: str, claim: str) -> None:
        async with self._sessionmaker() as session, session.begin():
            await session.execute(
                delete(IdempotencyRecord).where(
                    IdempotencyRecord.key == key,
                    IdempotencyRecord.record["claim"].as_string() == claim,
                )
            )


@dataclass(slots=True)
class BookingClaim:
    """The receipt owned by one validated booking request."""

    key: str
    fingerprint: str
    claim: str
    settled: bool = False


async def record_holds(session: AsyncSession, replies: list[tuple[BookingClaim, Response]]) -> None:
    """A group hold and its only recoverable token must commit together."""
    data = [
        {
            "key": owner.key,
            "claim": owner.claim,
            "result": {
                "fingerprint": owner.fingerprint,
                "status": response.status_code,
                "headers": {"content-type": response.headers["content-type"]},
                "body": bytes(response.body).decode("latin-1"),
            },
        }
        for owner, response in replies
    ]
    updated = await session.scalars(
        text(
            "UPDATE idempotency_records AS r SET record = x.result "
            "FROM jsonb_to_recordset(CAST(:data AS jsonb)) "
            "AS x(key text, claim text, result jsonb) "
            "WHERE r.key = x.key AND r.record->>'claim' = x.claim "
            "AND r.fingerprint = x.result->>'fingerprint' AND r.expires_at > :now "
            "RETURNING r.key"
        ),
        {"data": json.dumps(data), "now": clock.now()},
    )
    if len(updated.all()) != len(replies):
        raise RuntimeError("Booking receipt ownership changed")


class BookingReceipts:
    """Group key ownership checks for simultaneous seat requests.

    PostgreSQL still serializes each key against all other workers. Distinct
    claims for the same key in one batch must see the *first* fingerprint.
    """

    def __init__(self, store: PgStore) -> None:
        self._store = store
        self._claims = Batch(self._reserve)
        self._releases = Batch(self._release)

    async def reserve(self, key: str, fingerprint: str, claim: str) -> dict[str, Any] | None:
        future = self._claims.add((key, fingerprint, claim))
        try:
            return await asyncio.shield(future)
        except asyncio.CancelledError:
            # The shared query can commit after this client disconnects.
            if await future is None:
                await self.release(key, claim)
            raise

    async def _reserve(self, requests: list[tuple[str, str, str]]) -> list[dict[str, Any] | None]:
        if len(requests) == 1:
            return [await self._store.reserve(*requests[0])]
        first: dict[str, dict[str, str]] = {}
        for key, fingerprint, claim in requests:
            first.setdefault(key, {"fingerprint": fingerprint, "status": _PENDING, "claim": claim})
        now = clock.now()
        async with self._store._sessionmaker() as session, session.begin():
            # A stable key order avoids deadlocks between overlapping batches.
            inserted = await session.scalars(
                text(
                    "INSERT INTO idempotency_records (key, fingerprint, record, expires_at) "
                    "SELECT key, value->>'fingerprint', value, :expiry "
                    "FROM jsonb_each(CAST(:records AS jsonb)) ORDER BY key "
                    "ON CONFLICT (key) DO UPDATE SET fingerprint = EXCLUDED.fingerprint, "
                    "record = EXCLUDED.record, expires_at = EXCLUDED.expires_at "
                    "WHERE idempotency_records.expires_at <= :now RETURNING key"
                ),
                {
                    "records": json.dumps(first),
                    "expiry": now + timedelta(seconds=TTL_SECONDS),
                    "now": now,
                },
            )
            won = set(inserted)
            records: dict[str, dict[str, Any]] = {}
            if existing := first.keys() - won:
                rows = await session.scalars(
                    select(IdempotencyRecord).where(IdempotencyRecord.key.in_(existing))
                )
                records = {row.key: dict(row.record) for row in rows}
        results: list[dict[str, Any] | None] = []
        for key, _, _ in requests:
            if key in won:
                won.remove(key)
                results.append(None)
            else:
                results.append(records.get(key, first[key]))
        return results

    async def complete(self, key: str, claim: str, record: dict[str, Any]) -> None:
        await self._store.complete(key, claim, record)

    async def release(self, key: str, claim: str) -> None:
        await self._releases.add((key, claim))

    async def _release(self, requests: list[tuple[str, str]]) -> list[None]:
        if len(requests) == 1:
            await self._store.release(*requests[0])
            return [None]
        async with self._store._sessionmaker() as session, session.begin():
            await release_bookings(session, requests)
        return [None] * len(requests)


async def release_bookings(session: AsyncSession, requests: list[tuple[str, str]]) -> None:
    """Release only claims that still belong to these rejected requests."""
    await session.execute(
        text(
            "DELETE FROM idempotency_records r USING "
            "jsonb_to_recordset(CAST(:claims AS jsonb)) AS x(key text, claim text) "
            "WHERE r.key = x.key AND r.record->>'claim' = x.claim"
        ),
        {"claims": json.dumps([{"key": k, "claim": c} for k, c in requests])},
    )


class RedisStore:
    # Only the request that acquired the current claim may finish or release it.
    _SETTLE = """
        local record = redis.call('GET', KEYS[1])
        if not record or cjson.decode(record).claim ~= ARGV[1] then return 0 end
        if ARGV[2] == '' then return redis.call('DEL', KEYS[1]) end
        return redis.call('SET', KEYS[1], ARGV[2], 'KEEPTTL')
    """

    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    async def reserve(self, key: str, fingerprint: str, claim: str) -> dict[str, Any] | None:
        pending = json.dumps({"fingerprint": fingerprint, "status": _PENDING, "claim": claim})
        if await self._redis.set(f"idem:{key}", pending, nx=True, ex=TTL_SECONDS):
            return None
        raw = await self._redis.get(f"idem:{key}")
        # A failed request may release the key between SET NX and GET. A missing
        # value is never permission to run without our own reservation.
        return json.loads(raw) if raw else {"fingerprint": fingerprint, "status": _PENDING}

    async def complete(self, key: str, claim: str, record: dict[str, Any]) -> None:
        await self._redis.eval(self._SETTLE, 1, f"idem:{key}", claim, json.dumps(record))

    async def release(self, key: str, claim: str) -> None:
        await self._redis.eval(self._SETTLE, 1, f"idem:{key}", claim, "")


def _caller(request: Request) -> str:
    auth = request.headers.get("authorization", "")
    org = request.headers.get("x-resana-org", "")
    # the token itself is not stored; its hash plus the org scopes the key to this caller
    return hashlib.sha256(f"{org}\0{auth}".encode()).hexdigest()[:32]


class IdempotentRoute(APIRoute):
    """Route class: POSTs sending ``Idempotency-Key`` are deduplicated. Use on effectful routers."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handler = super().get_route_handler()

        async def route(request: Request) -> Response:
            key = request.headers.get("idempotency-key")
            # A dial request is an audited, fresh disclosure. A 24-hour receipt would
            # retain the raw number and replay it after branch access was revoked.
            if self.path.endswith("/applications/{application_id}/call"):
                return await handler(request)
            if request.method != "POST" or not key:
                return await handler(request)
            if "\x00" in key:
                return problem_response(
                    request, 400, "invalid-idempotency-key", "Invalid Idempotency-Key"
                )
            if len(key) > 255:
                return problem_response(
                    request, 400, "invalid-idempotency-key", "Idempotency-Key too long"
                )
            store: IdempotencyStore = request.app.state.idempotency
            if self.path.endswith("/applications/{token}/bookings") and isinstance(store, PgStore):
                store = store.bookings
            body = await request.body()
            target = request.url.path.encode()
            if query := request.scope.get("query_string"):
                target += b"\0" + query
            fingerprint = hashlib.sha256(target + b"\0" + body).hexdigest()
            scoped = f"{_caller(request)}:{key}"
            claim = secrets.token_hex(16)
            existing = await store.reserve(scoped, fingerprint, claim)
            if existing is not None:
                if existing["fingerprint"] != fingerprint:
                    return problem_response(
                        request, 422, "idempotency-key-reused", "Idempotency-Key reused"
                    )
                if existing["status"] == _PENDING:
                    return problem_response(
                        request, 409, "idempotency-in-progress", "Request still in progress"
                    )
                headers = {**existing["headers"], "Idempotent-Replayed": "true"}
                return Response(
                    existing["body"].encode("latin-1"),
                    status_code=existing["status"],
                    headers=headers,
                )

            booking_claim = None
            if isinstance(store, BookingReceipts):
                booking_claim = BookingClaim(scoped, fingerprint, claim)
                request.scope["fori.booking_claim"] = booking_claim

            async def receipt(
                exc_type: type[BaseException] | None,
                exc: BaseException | None,
                tb: TracebackType | None,
            ) -> None:
                if booking_claim is not None and booking_claim.settled:
                    return
                if exc_type is not None or response.status_code >= 400:
                    await store.release(scoped, claim)
                    return
                raw = bytes(response.body) if hasattr(response, "body") else b""
                headers = {
                    k: v
                    for k, v in response.headers.items()
                    if k.lower() in {"content-type", "etag", "location"}
                }
                await store.complete(
                    scoped,
                    claim,
                    {
                        "fingerprint": fingerprint,
                        "status": response.status_code,
                        "headers": headers,
                        "body": raw.decode("latin-1"),
                    },
                )

            # FastAPI closes function dependencies after the route returns. Enter
            # first so that the write commits and releases its DB connection before
            # we obtain another for the receipt. Otherwise a full pool deadlocks.
            stack: AsyncExitStack = request.scope["fastapi_function_astack"]
            stack.push_async_exit(receipt)
            response = await handler(request)
            return response

        return route
