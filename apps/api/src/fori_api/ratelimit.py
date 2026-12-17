"""Fixed-window rate limits (spec §6 "rate limits"): Valkey when configured, else PostgreSQL.

Counters live outside the request transaction, so a request that fails after counting (e.g. a
429 itself, or an invalid OTP) still counts. Responses carry ``RateLimit-*`` headers; exceeding a
limit is ``429 rate-limited`` (or ``otp-rate-limited``) with ``Retry-After``.
"""

import json
import time
from collections import Counter
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Protocol

from fastapi import Request, Response
from redis.asyncio import Redis
from redis.exceptions import NoPermissionError
from sqlalchemy import text

from fori_api.batch import Batch
from fori_api.db import SessionMaker
from fori_api.domain.tokens import keyed_hash
from fori_api.errors import Problem
from fori_api.settings import get_settings

# category → (limit, window seconds)
LIMITS: dict[str, tuple[int, int]] = {
    "public_read": (120, 60),
    "public_write": (30, 60),
    "beacon": (60, 60),
    "otp_phone": (3, 3600),
    "otp_ip": (20, 3600),
    "otp_prefix": (300, 3600),
    "user_read": (600, 60),
    "user_write": (120, 60),
    "offline_sync": (30, 60),
    "reports": (60, 60),
    "exports": (10, 3600),
    "service": (1200, 60),
    "mcp": (60, 60),
}


class Limiter(Protocol):
    async def hit(self, key: str, window: int) -> int: ...


class PgLimiter:
    def __init__(self, sessionmaker: SessionMaker) -> None:
        self._sessionmaker = sessionmaker
        self._tokens = Batch(self._increment_tokens)

    async def _increment_tokens(self, hits: list[tuple[str, datetime]]) -> list[int]:
        # Claim all hits for a bucket atomically, in a stable lock order.
        # Expand the final count back into each caller's individual position.
        counts = Counter(hits)
        data = [
            {"name": key, "bucket": start.isoformat(), "n": n} for (key, start), n in counts.items()
        ]
        async with self._sessionmaker() as session, session.begin():
            rows = await session.execute(
                text(
                    "INSERT INTO rate_counters (key, window_start, count, data) "
                    "SELECT name, bucket, n, '{}' FROM jsonb_to_recordset(CAST(:data AS jsonb)) "
                    "AS t(name text, bucket timestamptz, n int) ORDER BY name, bucket "
                    "ON CONFLICT (key, window_start) DO UPDATE SET "
                    "count = rate_counters.count + EXCLUDED.count "
                    "RETURNING key, window_start, count"
                ),
                {"data": json.dumps(data)},
            )
            previous = {(k, start): n - counts[k, start] for k, start, n in rows}
        result = []
        for hit in hits:
            previous[hit] += 1
            result.append(previous[hit])
        return result

    async def hit(self, key: str, window: int) -> int:
        start = datetime.fromtimestamp(int(time.time()) // window * window, UTC)
        if key.startswith("public_write:token:"):
            return await self._tokens.add((key[:160], start))
        async with self._sessionmaker() as session, session.begin():
            count = await session.scalar(
                text(
                    "INSERT INTO rate_counters (key, window_start, count, data) "
                    "VALUES (:k, :w, 1, '{}') ON CONFLICT (key, window_start) "
                    "DO UPDATE SET count = rate_counters.count + 1 RETURNING count"
                ),
                {"k": key[:160], "w": start},
            )
        return int(count or 0)


class RedisLimiter:
    def __init__(self, redis: Redis) -> None:
        self._redis = redis
        self._tokens = Batch(self._increment_tokens)

    # One ordered integer per request, including repeated links. All keys are
    # supplied explicitly and each batch is bounded by the event-loop queue.
    _COUNTS = """
        local counts = {}
        for i, key in ipairs(KEYS) do
            counts[i] = redis.call('INCR', key)
            redis.call('EXPIRE', key, ARGV[i], 'NX')
        end
        return counts
    """

    async def _increment_tokens(self, hits: list[tuple[str, int]]) -> list[int]:
        if not hits:
            return []
        keys = [key for key, _ in hits]
        lifetimes = [window + 5 for _, window in hits]
        try:
            counts = await self._redis.eval(self._COUNTS, len(keys), *keys, *lifetimes)
        except NoPermissionError as exc:
            # A server can allow transactions but prohibit EVAL itself. Never
            # retry an ambiguous transport failure or an error inside the script.
            if "eval" not in str(exc).lower():
                raise
        else:
            return [int(n) for n in counts]
        async with self._redis.pipeline(transaction=True) as commands:
            for key, window in hits:
                commands.incr(key)
                commands.expire(key, window + 5, nx=True)
            results = await commands.execute()
        return [int(count) for count in results[::2]]

    async def hit(self, key: str, window: int) -> int:
        bucket = f"rl:{key}:{int(time.time()) // window}"
        if key.startswith("public_write:token:"):
            return await self._tokens.add((bucket, window))
        count = int(await self._redis.incr(bucket))
        if count == 1:
            await self._redis.expire(bucket, window + 5)
        return count


class WithoutRateLimits:
    """A limiter on which no rate limit in LIMITS trips (``FORI_RATE_LIMITS=false``); the daily
    quotas :func:`check` is given (``quota=``) still count on the real one."""

    def __init__(self, inner: Limiter) -> None:
        self._inner = inner

    async def hit(self, key: str, window: int) -> int:
        return 0 if key.split(":", 1)[0] in LIMITS else await self._inner.hit(key, window)


def client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def ip_hash(request: Request) -> str:
    return keyed_hash(get_settings().secret_bytes, f"ip:{client_ip(request)}")[:32]


async def check(
    request: Request,
    response: Response | None,
    category: str,
    subject: str,
    *,
    slug: str = "rate-limited",
    silent: bool = False,
    quota: tuple[int, int] | None = None,
) -> bool:
    """Count one hit; False (silent) or 429 when over the limit (``quota`` overrides LIMITS)."""
    limit, window = quota or LIMITS[category]
    limiter: Limiter = request.app.state.limiter
    count = await limiter.hit(f"{category}:{subject}", window)
    reset = window - int(time.time()) % window
    if response is not None:
        # Raised problems bypass FastAPI's pending response. Retain only these
        # public counters so an exception cannot discard them or copy cookies.
        headers = {
            "RateLimit-Limit": str(limit),
            "RateLimit-Remaining": str(max(0, limit - count)),
            "RateLimit-Reset": str(reset),
        }
        response.headers.update(headers)
        request.scope["fori.rate_headers"] = headers
    if count <= limit:
        return True
    if silent:
        return False
    title = "Too many code requests" if slug == "otp-rate-limited" else "Too many requests"
    raise Problem(429, slug, title, retry_after=reset, category=category)


def limit(category: str) -> Callable[[Request, Response], Awaitable[None]]:
    """Dependency for a whole route, keyed by client IP (public routes)."""

    async def dependency(request: Request, response: Response) -> None:
        await check(request, response, category, ip_hash(request))

    return dependency
