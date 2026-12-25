"""Messenger connections against the real Telegram Bot API.

A bot whose token Telegram no longer accepts gets a problem back for the post. The connection is
marked `error` and `core.connection.failed` goes out, so a person can reconnect. Both survive the
failed request's rollback.

The success path needs a real bot token and channel, which this suite does not have, so it is not
exercised here. Bale's API (tapi.bale.ai) is not reachable from every network, so it is not tested
either."""

import secrets
from datetime import UTC, datetime

import pytest
from harness import Core, new_org, service, sign_up
from sqlalchemy import select

from resana_core.crypto import seal
from resana_core.kit.ids import new_id
from resana_core.models import Connection, OutboxEvent

pytestmark = pytest.mark.network

V1 = "/platform/v1"


async def test_a_bot_telegram_refuses_marks_the_connection_and_tells_products(
    core: Core,
) -> None:
    owner = await sign_up(core, "Channel Owner")
    org = await new_org(core, owner, "Channel Owner Co")
    fori = await service(core, "fori-api", org)
    # A connection made while its token worked; the token has since been revoked at Telegram.
    connection_id = new_id("conn")
    async with core.rt.sessionmaker() as session, session.begin():
        connection = Connection(
            id=connection_id,
            org_id=org,
            provider="telegram",
            kind="channel",
            display_name="Jobs channel",
            status="active",
            config={"chat_id": "@resana_jobs_test", "title": "Jobs", "username": "resana_jobs"},
            created_by=owner.user_id,
            verified_at=datetime.now(UTC),
        )
        connection.secret_sealed = seal(
            f"{secrets.randbelow(10**9)}:revoked-{secrets.token_hex(8)}",
            purpose="connection",
            context=connection_id,
        )
        session.add(connection)

    posted = await core.http.post(
        f"{V1}/connectors/{connection_id}/messages",
        json={"text": "Barista wanted in Tehran", "url": "https://example.org/jobs/1"},
        headers={**fori, "Idempotency-Key": secrets.token_hex(8)},
    )
    assert posted.status_code == 422, posted.text
    assert posted.json()["type"].endswith("provider_invalid_token")

    async with core.rt.sessionmaker() as session:
        stored = await session.get(Connection, connection_id)
        events = (
            await session.scalars(select(OutboxEvent).where(OutboxEvent.key == connection_id))
        ).all()
    assert stored is not None
    assert stored.status == "error"
    assert stored.last_error
    failed = [e.payload["data"] for e in events if e.payload["type"] == "core.connection.failed"]
    assert failed == [
        {
            "connection_id": connection_id,
            "org_id": org,
            "provider": "telegram",
            "kind": "channel",
            "reason": "invalid_token",
            "product": "fori",
        }
    ]
    listed = await core.http.get(f"{V1}/connections", headers=fori)
    assert listed.status_code == 200, listed.text
