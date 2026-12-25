"""Platform basics against PostgreSQL 18.

Health, /v1/me, auth errors, idempotency, RLS, outbox relay, consumers and MCP.
"""

import time
import uuid
from collections.abc import Callable
from typing import Any

import pytest
from fastapi import APIRouter, FastAPI, Response
from httpx import ASGITransport, AsyncClient
from pydantic import BaseModel
from sqlalchemy import select, text

from fori_api.db import system_session, tenant_session
from fori_api.events.consumer import handle
from fori_api.events.handlers import HANDLERS
from fori_api.events.outbox import audit, emit
from fori_api.events.relay import relay_once
from fori_api.idempotency import IdempotentRoute
from fori_api.models.platform import OutboxEvent
from fori_api.settings import get_settings
from fori_common.cloudevents import loads

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


async def test_health(client: AsyncClient) -> None:
    assert (await client.get("/livez")).json() == {"status": "ok"}
    assert (await client.get("/readyz")).json() == {"status": "ok"}
    metrics = await client.get("/metrics")
    assert "http_server_request_duration_seconds" in metrics.text


async def test_fori_acts_for_an_org_only_while_resana_has_it_installed(
    people: Any, client: AsyncClient, world: dict[str, Any], h: Any
) -> None:
    core, org = people.core, people.org("org_test")
    admin = core.people["usr_admin"]
    staff = {"managers": [people.uid("usr_manager_b")]}
    core.set_installed(org, admin, installed=False)
    try:
        assert "fori" not in core.installed(org, admin)
        # the branch's staff are checked against the org's members in Core, with Fori's service
        # token, which Core now refuses: final, and said as such
        refused = await client.put(f"/v1/branches/{world['b']}/staff", json=staff, headers=h.key())
        assert refused.status_code == 409, refused.text
        assert refused.json()["code"] == "not_installed"
    finally:
        core.set_installed(org, admin, installed=True)
    assert core.installed(org, admin)["fori"] == "owner"
    await h.ok(await client.put(f"/v1/branches/{world['b']}/staff", json=staff, headers=h.key()))


async def test_me_reports_orgs_and_relations(
    people: Any, client: AsyncClient, as_user: Callable[..., Any]
) -> None:
    me = (await client.get("/v1/me")).json()
    assert me["name"] == "نگار احمدی"
    assert me["org_id"] == people.org("org_test")
    assert set(me["relations"]) == {"owner", "admin", "member"}
    as_user("usr_member")
    assert (await client.get("/v1/me")).json()["relations"] == ["member"]


async def test_unauthenticated_requests_get_a_problem(app: FastAPI) -> None:
    app.dependency_overrides.clear()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as anon:
        response = await anon.get("/v1/me", headers={"Accept-Language": "en"})
    assert response.status_code == 401
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["title"] == "Authentication required"


class Note(BaseModel):
    text: str


async def test_idempotency_key_replays_and_rejects_reuse(app: FastAPI, client: AsyncClient) -> None:
    calls: list[str] = []
    router = APIRouter(route_class=IdempotentRoute)

    @router.post("/v1/_notes", status_code=201)
    async def create_note(note: Note, response: Response) -> dict[str, str]:
        calls.append(note.text)
        response.headers["ETag"] = '"1"'
        return {"id": f"note_{len(calls)}", "text": note.text}

    app.include_router(router)
    key = {"Idempotency-Key": str(uuid.uuid4())}
    first = await client.post("/v1/_notes", json={"text": "سلام"}, headers=key)
    again = await client.post("/v1/_notes", json={"text": "سلام"}, headers=key)
    assert first.status_code == again.status_code == 201
    assert again.json() == first.json()
    assert again.headers["etag"] == '"1"'
    assert again.headers["idempotent-replayed"] == "true"
    assert calls == ["سلام"]
    reused = await client.post("/v1/_notes", json={"text": "دیگر"}, headers=key)
    assert reused.status_code == 422
    assert reused.json()["code"] == "idempotency_key_reused"

    # invalid input stores nothing: corrected, the same form posts again under its key
    form = {"Idempotency-Key": str(uuid.uuid4())}
    refused = await client.post("/v1/_notes", json={"text": ["نه"]}, headers=form)
    assert refused.status_code == 422
    assert refused.json()["code"] == "validation_error"
    corrected = await client.post("/v1/_notes", json={"text": "درست"}, headers=form)
    assert corrected.status_code == 201
    assert calls == ["سلام", "درست"]
    no_key = await client.post("/v1/_notes", json={"text": "بدون کلید"})
    assert no_key.status_code == 201
    assert len(calls) == 3


async def test_row_level_security_isolates_tenants(
    app: FastAPI, database_urls: tuple[str, str]
) -> None:
    from sqlalchemy.ext.asyncio import create_async_engine

    owner = create_async_engine(database_urls[0])
    async with owner.begin() as conn:
        await conn.execute(
            text(
                "CREATE TABLE IF NOT EXISTS rls_probe "
                "(id text primary key, tenant_id text not null)"
            )
        )
        await conn.execute(text("ALTER TABLE rls_probe ENABLE ROW LEVEL SECURITY"))
        await conn.execute(text("ALTER TABLE rls_probe FORCE ROW LEVEL SECURITY"))
        await conn.execute(text("DROP POLICY IF EXISTS tenant_isolation ON rls_probe"))
        from fori_api.migrations.rls import POLICY

        await conn.execute(
            text(
                f"CREATE POLICY tenant_isolation ON rls_probe "
                f"USING ({POLICY}) WITH CHECK ({POLICY})"
            )
        )
        await conn.execute(text("GRANT SELECT, INSERT ON rls_probe TO fori_app"))
    await owner.dispose()

    sessionmaker = app.state.sessionmaker
    async with tenant_session(sessionmaker, "org_a") as session:
        await session.execute(text("INSERT INTO rls_probe VALUES ('a1', 'org_a')"))
    async with tenant_session(sessionmaker, "org_b") as session:
        await session.execute(text("INSERT INTO rls_probe VALUES ('b1', 'org_b')"))
        assert (await session.execute(text("SELECT id FROM rls_probe"))).scalars().all() == ["b1"]
    with pytest.raises(Exception, match="row-level security"):
        async with tenant_session(sessionmaker, "org_b") as session:
            await session.execute(text("INSERT INTO rls_probe VALUES ('x', 'org_a')"))
    async with sessionmaker() as session:
        assert (await session.execute(text("SELECT count(*) FROM rls_probe"))).scalar_one() == 0
    async with system_session(sessionmaker) as session:
        assert (await session.execute(text("SELECT count(*) FROM rls_probe"))).scalar_one() == 2


async def _from_bus(
    kafka: str, topic: str, match: Callable[[dict[str, Any]], bool]
) -> tuple[bytes, dict[str, Any]]:
    """The first event on ``topic`` of the real bus (Core's Redpanda) that ``match`` accepts."""
    from aiokafka import AIOKafkaConsumer

    consumer = AIOKafkaConsumer(
        topic,
        bootstrap_servers=kafka,
        group_id=f"fori-test-{uuid.uuid4().hex}",
        auto_offset_reset="earliest",
        enable_auto_commit=False,
    )
    await consumer.start()
    try:
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            for records in (await consumer.getmany(timeout_ms=500)).values():
                for record in records:
                    event = loads(record.value)
                    if match(event):
                        return record.value, dict(event)
    finally:
        await consumer.stop()
    raise AssertionError(f"no matching event on {topic}")


async def test_outbox_is_relayed_once(people: Any, app: FastAPI) -> None:
    from aiokafka import AIOKafkaProducer

    sessionmaker = app.state.sessionmaker
    async with tenant_session(sessionmaker, people.org("org_test")) as session:
        event_id = emit(
            session,
            type="fori.thing.created",
            subject="thg_1",
            data={"thing_id": "thg_1"},
            tenant_id=people.org("org_test"),
        )
        audit(
            session,
            tenant_id=people.org("org_test"),
            actor=people.uid("usr_admin"),
            action="thing.create",
            target="thg_1",
        )
    producer = AIOKafkaProducer(bootstrap_servers=people.core.kafka)
    await producer.start()
    try:
        assert await relay_once(sessionmaker, producer) >= 2
        assert await relay_once(sessionmaker, producer) == 0
    finally:
        await producer.stop()
    _, event = await _from_bus(people.core.kafka, "fori.thing", lambda e: e["id"] == event_id)
    assert event["tenantid"] == people.org("org_test")
    await _from_bus(
        people.core.kafka,
        "core.audit.ingest",
        lambda e: e["data"].get("action") == "thing.create",
    )
    async with system_session(sessionmaker) as session:
        row = await session.get(OutboxEvent, event_id)
        assert row is not None
        assert row.published_at is not None


async def test_consumers_are_idempotent(people: Any, app: FastAPI, h: Any) -> None:
    """A delivered event is handled once: the second delivery of the same id is skipped, and an
    event type Fori does not consume is acknowledged without effect. Both come from Core."""
    platform = app.state.platform
    grant_id = await platform.create_grant(
        subject="hire:fori:app_idempotency",
        contact=h.e164(h.PHONE),
        audience=f"org:{people.org('org_test')}",
        purpose=get_settings().hire_handover_purpose,
        data=["name", "phone"],
        org_id=people.org("org_test"),
    )
    await platform.revoke_grant(grant_id)
    raw, _ = await _from_bus(
        people.core.kafka,
        "core.consent",
        lambda e: e["type"] == "core.consent.revoked" and e["data"].get("grant_id") == grant_id,
    )
    assert await handle(app.state.sessionmaker, platform, HANDLERS, raw)
    assert not await handle(app.state.sessionmaker, platform, HANDLERS, raw)
    # Core announced each test person's sign-up; Fori has nothing to do with it
    created, event = await _from_bus(
        people.core.kafka, "core.user", lambda e: e["type"] == "core.user.created"
    )
    assert event["type"] not in HANDLERS
    assert not await handle(app.state.sessionmaker, platform, HANDLERS, created)


async def test_system_session_sees_outbox(people: Any, app: FastAPI) -> None:
    async with tenant_session(app.state.sessionmaker, people.org("org_test")) as session:
        event_id = emit(
            session,
            type="fori.thing.created",
            subject="thg_2",
            data={},
            tenant_id=people.org("org_test"),
        )
    async with system_session(app.state.sessionmaker) as session:
        assert (await session.scalars(select(OutboxEvent.id))).all() == [event_id]
