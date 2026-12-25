"""fori-scheduler's loops against PostgreSQL (they live here because they share the API's
database fixtures): holds, messages with the KEDA gauge, the waitlist, no-shows, rolling slots
under an advisory lock, capacity, count reconciliation, exports and the tick that survives a
failing loop."""

from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import text

from fori_api import clock
from fori_api.db import tenant_session
from fori_api.models.scheduling import Slot
from fori_scheduler import loops

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


async def test_each_loop_does_its_part(
    people: Any,
    app: Any,
    client: AsyncClient,
    as_user: Callable[..., Any],
    world: dict[str, Any],
    h: Any,
) -> None:
    sessionmaker = app.state.sessionmaker
    first = await h.apply_to(client, world, phone="09129990001")
    second = await h.apply_to(client, world, phone="09129990002")
    slot = next(s for s in first["slots"] if s["branch_id"] == world["a"])
    await h.ok(
        await client.post(
            f"/v1/public/applications/{first['candidate_token']}/bookings",
            json={"slot_id": slot["slot_id"]},
            headers=h.key(),
        )
    )
    assert await loops.messages(sessionmaker, app.state.platform) >= 2
    assert loops.DUE._value.get() >= 2  # the gauge KEDA scales on

    clock.travel(timedelta(minutes=11))
    assert await loops.holds(sessionmaker, app.state.platform) == 1
    assert await loops.holds(sessionmaker, app.state.platform) == 0

    await h.ok(
        await client.post(
            f"/v1/public/applications/{second['candidate_token']}/waitlist",
            json={"branch_id": world["b"]},
            headers=h.key(),
        ),
        201,
    )
    assert await loops.waitlist(sessionmaker, app.state.platform) == 1, (
        "free seats exist at that branch"
    )
    assert await loops.waitlist(sessionmaker, app.state.platform) == 0

    async with tenant_session(sessionmaker, people.org("org_test")) as session:
        row = await session.get(Slot, slot["slot_id"])
        assert row is not None
        row.booked_count = 7
    assert await loops.reconcile(sessionmaker, app.state.platform) >= 1
    assert await loops.reconcile(sessionmaker, app.state.platform) == 0

    assert await loops.slots(sessionmaker, app.state.platform) == 0, "the horizon is already there"
    clock.travel(timedelta(days=3))
    assert await loops.slots(sessionmaker, app.state.platform) > 0
    assert await loops.capacity(sessionmaker, app.state.platform) == 0
    assert await loops.no_shows(sessionmaker, app.state.platform) == 0
    assert await loops.export_jobs(sessionmaker, app.state.platform) == 0


async def test_daily_work_runs_in_one_replica_only(app: Any) -> None:
    import zlib

    sessionmaker = app.state.sessionmaker
    key = zlib.crc32(b"fori-scheduler:slots")
    async with sessionmaker() as holder:
        assert await holder.scalar(text("SELECT pg_try_advisory_lock(:k)"), {"k": key})
        assert await loops.slots(sessionmaker, app.state.platform) == 0
        await holder.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": key})

    async def work() -> int:
        return 5

    assert await loops.exclusive(sessionmaker, "anything", work) == 5


async def test_a_failing_loop_never_stops_the_others(app: Any) -> None:
    ran: list[str] = []

    async def broken(*_: object) -> int:
        raise RuntimeError("boom")

    async def fine(*_: object) -> int:
        ran.append("fine")
        return 2

    plan = [loops.Loop("broken", broken, every=1), loops.Loop("fine", fine, every=1)]
    await loops.tick(plan, app.state.sessionmaker, app.state.platform, 10.0)
    assert ran == ["fine"]
    await loops.tick(plan, app.state.sessionmaker, app.state.platform, 10.5)
    assert ran == ["fine"], "not due again within its period"
    assert loops.RUNS.labels("broken", "error")._value.get() >= 1


async def test_health_endpoint_answers_probes_and_prometheus() -> None:
    import anyio

    from fori_scheduler.__main__ import serve_health

    async with anyio.create_task_group() as tg:
        tg.start_soon(serve_health, 18761)
        await anyio.sleep(0.2)
        for path, expected in (("/livez", b'{"status":"ok"}'), ("/metrics", b"fori_scheduler")):
            stream = await anyio.connect_tcp("127.0.0.1", 18761)
            async with stream:
                await stream.send(f"GET {path} HTTP/1.1\r\nHost: x\r\n\r\n".encode())
                chunks = b""
                with anyio.move_on_after(2):
                    while True:
                        try:
                            chunks += await stream.receive()
                        except anyio.EndOfStream:
                            break
            assert expected in chunks
        tg.cancel_scope.cancel()
