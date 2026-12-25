"""Optional full-stack browser check. Build apps/apply standalone first.

Run with FORI_BROWSER_CHECK=1 and CHROMIUM in an isolated test environment.
Uses the local PostgreSQL fixture, recording Core and no delivery workers.
"""

import asyncio
import json
import os
import socket
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
import uvicorn
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select
from starlette.responses import Response
from starlette.types import Message, Receive, Scope, Send

from fori_api import clock
from fori_api.ids import new_id
from fori_api.models import Application, Booking, OutboxEvent, ScheduledMessage, Slot
from fori_api.ratelimit import PgLimiter
from fori_api.services import tokens

APPLY = Path(__file__).resolve().parents[3] / "apply"

pytestmark = [
    pytest.mark.integration,
    pytest.mark.anyio,
    pytest.mark.skipif(
        os.environ.get("FORI_BROWSER_CHECK") != "1", reason="Needs built portal and Chromium"
    ),
]


class BookingTraffic:
    """Synchronize the initial requests and interrupt one later confirmation before dispatch."""

    def __init__(self, app: FastAPI) -> None:
        self.app = app
        self.barrier = asyncio.Barrier(2)
        self.keys: list[bytes] = []
        self.statuses: dict[int, int] = {}
        self.replays: list[int] = []

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope.get("method") != "POST" or not scope["path"].endswith("/bookings"):
            return await self.app(scope, receive, send)
        self.keys.append(dict(scope["headers"])[b"idempotency-key"])
        number = len(self.keys)
        if number <= 2:
            await asyncio.wait_for(self.barrier.wait(), timeout=15)

        async def observe(message: Message) -> None:
            if message["type"] == "http.response.start":
                self.statuses[number] = message["status"]
                if dict(message["headers"]).get(b"idempotent-replayed") == b"true":
                    self.replays.append(number)
            await send(message)

        if number == 5:
            await Response(status_code=503)(scope, receive, observe)
            return
        await self.app(scope, receive, observe)


async def test_last_seat_in_two_browsers(app: FastAPI, shop: Any, client: AsyncClient) -> None:
    assert await asyncio.to_thread((APPLY / ".next/standalone/apps/apply/server.js").is_file)
    # The default API fixture freezes time. Both processes must agree on hold expiry.
    clock.reset()
    people = [await shop.person(name, status="eligible") for name in ("نازنین", "کیان")]
    slots = [new_id("slt"), new_id("slt")]
    async with shop.session() as session:
        links = []
        for person in people:
            application = await session.get(Application, person)
            assert application
            links.append(await tokens.issue(session, application, "portal"))
        for i, slot_id in enumerate(slots):
            session.add(
                Slot(
                    id=slot_id,
                    tenant_id=shop.org,
                    branch_id=shop.branches["here"],
                    kind="group_interview",
                    starts_at=clock.now().replace(hour=7, minute=0, second=0, microsecond=0)
                    + timedelta(days=3 + i),
                    duration_min=60,
                    capacity=1,
                    effective_capacity=1,
                )
            )

    # The shared local fixture normally disables rate limits. Exercise the real PostgreSQL limiter.
    app.state.limiter = PgLimiter(app.state.sessionmaker)
    traffic = BookingTraffic(app)
    config = uvicorn.Config(
        traffic, lifespan="off", access_log=False, log_level="warning", ws="none"
    )
    server = uvicorn.Server(config)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        listener.listen()
        task = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            browser = await asyncio.create_subprocess_exec(
                "node",
                "e2e/last-seat.mjs",
                cwd=APPLY,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
            )
            try:
                case = json.dumps({"port": port, "links": links, "slots": slots}).encode()
                output, _ = await asyncio.wait_for(browser.communicate(case), timeout=75)
            finally:
                if browser.returncode is None:
                    browser.kill()
                    await browser.wait()
            assert browser.returncode == 0, traffic.statuses
            result = json.loads(output)
        finally:
            server.should_exit = True
            await asyncio.wait_for(task, timeout=10)

    assert sorted([traffic.statuses[1], traffic.statuses[2]]) == [200, 409]
    assert [traffic.statuses[i] for i in range(3, 8)] == [200, 200, 503, 200, 200]
    assert traffic.replays == [6]
    assert len(traffic.keys) == 7
    assert traffic.keys[3:5] == traffic.keys[5:7]
    assert traffic.keys[4] == traffic.keys[3] + b":confirm"
    assert len(set(traffic.keys)) == 5

    # Exact HTTP retries must work after the confirmation already consumed the hold token.
    # A different link or changed payload must never obtain a receipt through that same key.
    winner = result["winner"]
    portal = f"/v1/public/applications/{links[winner]}/bookings"
    other = f"/v1/public/applications/{links[1 - winner]}/bookings"
    held_key = traffic.keys[0 if traffic.statuses[1] == 200 else 1].decode()
    headers = {"Idempotency-Key": held_key}
    original = {"slot_id": slots[0]}
    hold = await client.post(portal, json=original, headers=headers)
    assert hold.status_code == 200
    assert hold.headers["idempotent-replayed"] == "true"
    confirmation = await client.post(
        portal,
        json={"hold_token": hold.json()["hold_token"]},
        headers={"Idempotency-Key": held_key + ":confirm"},
    )
    assert confirmation.status_code == 200
    assert confirmation.headers["idempotent-replayed"] == "true"
    assert confirmation.json()["booking_id"] == result["references"][0]
    for path, body in ((other, original), (portal, {"slot_id": slots[1]})):
        rejected = await client.post(path, json=body, headers=headers)
        assert rejected.status_code == 422
        assert rejected.json()["code"] == "idempotency_key_reused"
        assert "hold_token" not in rejected.json()
    stale = await client.post(
        portal, json=original, headers={"Idempotency-Key": "new-stale-request"}
    )
    assert stale.status_code == 409
    assert stale.json()["code"] == "active_booking_exists"
    async with shop.session() as session:
        rows = (await session.scalars(select(Booking))).all()
        assert len(rows) == 2
        for idx, row in enumerate(sorted(rows, key=lambda booking: slots.index(booking.slot_id))):
            assert row.status == "booked"
            assert row.id == result["references"][idx]
            assert row.application_id == people[(result["winner"] + idx) % 2]
        seats = (await session.scalars(select(Slot))).all()
        assert {slot.id: slot.booked_count for slot in seats} == dict.fromkeys(slots, 1)
        queued = (
            await session.scalars(select(ScheduledMessage).where(ScheduledMessage.kind == "booked"))
        ).all()
        assert len(queued) == 2
        assert {m.ref_id for m in queued} == set(result["references"])
        assert all(m.status == "pending" and m.sent_at is None for m in queued)
        events = [json.loads(row.payload) for row in await session.scalars(select(OutboxEvent))]
        booked = [event for event in events if event["type"] == "fori.interview.booked"]
        assert len(booked) == 2
        assert {event["data"]["booking_id"] for event in booked} == set(result["references"])
