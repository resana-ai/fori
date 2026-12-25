"""Console rate accounting uses the verified person, independent of the selected workspace."""

from collections.abc import Callable
from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select

from fori_api import ratelimit
from fori_api.models.work import RateCounter
from fori_api.security import Principal

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


@pytest.fixture
def limits(app: FastAPI, monkeypatch: pytest.MonkeyPatch) -> Callable[[], None]:
    assert ratelimit.LIMITS["user_read"] == (600, 60)
    assert ratelimit.LIMITS["user_write"] == (120, 60)
    app.state.limiter = ratelimit.PgLimiter(app.state.sessionmaker)
    clock = [1_800_000_000]
    monkeypatch.setattr(ratelimit, "time", SimpleNamespace(time=lambda: clock[0]))
    monkeypatch.setitem(ratelimit.LIMITS, "user_read", (1, 60))
    monkeypatch.setitem(ratelimit.LIMITS, "user_write", (1, 60))

    def next_minute() -> None:
        clock[0] += 60

    return next_minute


async def test_reads_share_one_person_counter_and_resume_after_reset(
    client: AsyncClient,
    act: Any,
    caller: dict[str, Principal],
    shop: Any,
    limits: Callable[[], None],
) -> None:
    act("admin")
    path = "/v1/requisitions"
    first = await client.get(path)
    assert first.status_code == 200
    assert first.headers["ratelimit-remaining"] == "0"
    caller["now"] = replace(caller["now"], token="fresh-session")
    blocked = await client.get("/v1/role-templates")
    assert blocked.status_code == 429
    assert blocked.headers["retry-after"] == "60"
    assert blocked.json()["category"] == "user_read"
    act("manager")
    assert (await client.get(path)).status_code == 200
    act("admin", agent=True)
    assert (await client.get(path)).status_code == 200
    async with shop.session() as session:
        rows = list(await session.scalars(select(RateCounter)))
        assert sorted(row.count for row in rows) == [1, 2]
        assert all(row.key.startswith("user_read:") for row in rows)
        assert all("admin" not in row.key and "manager" not in row.key for row in rows)
    limits()
    act("admin")
    assert (await client.get(path)).status_code == 200


async def test_receipt_replay_does_not_spend_a_second_write(
    client: AsyncClient,
    act: Any,
    key: Callable[[], dict[str, str]],
    limits: Callable[[], None],
) -> None:
    act("admin")
    path = "/v1/role-templates"
    headers = key()
    payload = {"title": "Stockroom associate"}
    created = await client.post(path, json=payload, headers=headers)
    assert created.status_code == 201
    assert created.headers["ratelimit-remaining"] == "0"
    repeated = await client.post(path, json=payload, headers=headers)
    assert repeated.status_code == 201
    assert repeated.headers["idempotent-replayed"] == "true"
    assert repeated.json() == created.json()
    following = {"title": "Sales associate"}
    next_key = key()
    delayed = await client.post(path, json=following, headers=next_key)
    assert delayed.status_code == 429
    assert delayed.json()["category"] == "user_write"
    records = await client.get(path)
    assert records.status_code == 200
    assert [row["id"] for row in records.json() if not row["system"]] == [created.json()["id"]]
    limits()
    retried = await client.post(path, json=following, headers=next_key)
    assert retried.status_code == 201
    assert retried.json()["title"] == following["title"]
