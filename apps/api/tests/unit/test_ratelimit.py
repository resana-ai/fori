"""Rate limits switched off for a throwaway stack leave the daily quotas counting."""

import pytest

from fori_api.ratelimit import LIMITS, WithoutRateLimits

pytestmark = pytest.mark.anyio


class _Counting:
    def __init__(self) -> None:
        self.keys: list[str] = []

    async def hit(self, key: str, window: int) -> int:
        self.keys.append(key)
        return len(self.keys)


async def test_without_rate_limits_no_limit_trips_but_quotas_still_count() -> None:
    inner = _Counting()
    limiter = WithoutRateLimits(inner)
    assert "public_write" in LIMITS
    assert "send_link_phone" not in LIMITS
    assert [await limiter.hit("public_write:ip_1", 60) for _ in range(50)] == [0] * 50
    assert await limiter.hit("otp_phone:98912", 3600) == 0
    # a daily quota passed to check() (quota=) is not a rate limit: it keeps counting
    assert await limiter.hit("send_link_phone:k_1", 86400) == 1
    assert inner.keys == ["send_link_phone:k_1"]
