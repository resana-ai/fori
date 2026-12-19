"""Chat state for 24 hours, update de-duplication and a per-chat rate limit.

Valkey when ``FORI_BOT_REDIS_URL`` is set (several replicas), else process memory (one replica,
local runs and tests). Nothing here identifies a person beyond the messenger chat id.
"""

import json
import time
from typing import Any, Protocol

from redis.asyncio import Redis

TTL_SECONDS = 24 * 3600


class Store(Protocol):
    async def get(self, key: str) -> dict[str, Any] | None: ...
    async def put(self, key: str, value: dict[str, Any]) -> None: ...
    async def drop(self, key: str) -> None: ...
    async def first_time(self, key: str, ttl: int) -> bool: ...
    async def hit(self, key: str, window: int) -> int: ...


class MemoryStore:
    def __init__(self) -> None:
        self._data: dict[str, tuple[float, Any]] = {}

    def _live(self, key: str) -> Any:
        found = self._data.get(key)
        if found is None or found[0] < time.monotonic():
            self._data.pop(key, None)
            return None
        return found[1]

    async def get(self, key: str) -> dict[str, Any] | None:
        value = self._live(f"state:{key}")
        return dict(value) if value is not None else None

    async def put(self, key: str, value: dict[str, Any]) -> None:
        self._data[f"state:{key}"] = (time.monotonic() + TTL_SECONDS, dict(value))

    async def drop(self, key: str) -> None:
        self._data.pop(f"state:{key}", None)

    async def first_time(self, key: str, ttl: int) -> bool:
        if self._live(f"seen:{key}") is not None:
            return False
        self._data[f"seen:{key}"] = (time.monotonic() + ttl, True)
        return True

    async def hit(self, key: str, window: int) -> int:
        bucket = f"rate:{key}:{int(time.time()) // window}"
        count = int(self._live(bucket) or 0) + 1
        self._data[bucket] = (time.monotonic() + window, count)
        return count


class RedisStore:
    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    async def get(self, key: str) -> dict[str, Any] | None:
        raw = await self._redis.get(f"fori-bot:state:{key}")
        return dict(json.loads(raw)) if raw else None

    async def put(self, key: str, value: dict[str, Any]) -> None:
        await self._redis.set(
            f"fori-bot:state:{key}", json.dumps(value, ensure_ascii=False), ex=TTL_SECONDS
        )

    async def drop(self, key: str) -> None:
        await self._redis.delete(f"fori-bot:state:{key}")

    async def first_time(self, key: str, ttl: int) -> bool:
        return bool(await self._redis.set(f"fori-bot:seen:{key}", "1", nx=True, ex=ttl))

    async def hit(self, key: str, window: int) -> int:
        bucket = f"fori-bot:rate:{key}:{int(time.time()) // window}"
        count = int(await self._redis.incr(bucket))
        if count == 1:
            await self._redis.expire(bucket, window + 5)
        return count
