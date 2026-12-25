"""Smoke test of a running Core stack (scripts/smoke.sh starts one with compose).

Everything goes through the published ports, the way a product reaches Core: the worker in its own
container mails the sign-up code, the relay puts events on Redpanda and files land in MinIO.
Skipped unless CORE_SMOKE_URL names the stack.
"""

import asyncio
import json
import os
import secrets
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

import httpx
import pytest
from aiokafka import AIOKafkaConsumer
from harness import Mailpit, Person, new_org, sign_up

URL = os.environ.get("CORE_SMOKE_URL", "")
MAILPIT = os.environ.get("CORE_SMOKE_MAILPIT", "")
KAFKA = os.environ.get("CORE_SMOKE_KAFKA", "")

pytestmark = [
    pytest.mark.smoke,
    pytest.mark.anyio,
    pytest.mark.skipif(not URL, reason="set CORE_SMOKE_URL (scripts/smoke.sh does)"),
]


@dataclass
class Stack:
    """What harness.sign_up needs from Core; the worker container delivers the mail."""

    base_url: str
    http: httpx.AsyncClient
    mailpit: Mailpit
    tokens: dict[str, str] = field(default_factory=dict)

    async def deliver_mail(self) -> None:
        return None

    async def service_token(self, client_id: str, scope: str = "platform") -> str:
        response = await self.http.post(
            "/oauth/token",
            data={"grant_type": "client_credentials", "scope": scope},
            auth=(client_id, f"{client_id}-dev-secret"),
        )
        assert response.status_code == 200, response.text
        return str(response.json()["access_token"])


@pytest.fixture
async def stack() -> AsyncIterator[Stack]:
    async with httpx.AsyncClient(base_url=URL, timeout=30) as http:
        yield Stack(URL, http, Mailpit("", 0, MAILPIT))


async def _event(topic: str, kind: str, match: dict[str, Any]) -> dict[str, Any]:
    consumer = AIOKafkaConsumer(
        topic,
        bootstrap_servers=KAFKA,
        group_id=f"smoke-{secrets.token_hex(4)}",
        auto_offset_reset="earliest",
        enable_auto_commit=False,
    )
    await consumer.start()
    try:
        async with asyncio.timeout(60):
            async for record in consumer:
                event = json.loads(record.value or b"{}")
                data = event.get("data") or {}
                if event.get("type") == kind and all(data.get(k) == v for k, v in match.items()):
                    return dict(event)
    finally:
        await consumer.stop()
    raise AssertionError(f"no {kind} on {topic}")


async def test_a_product_signs_people_in_and_uses_the_platform(stack: Stack) -> None:
    ready = await stack.http.get("/readyz")
    assert ready.status_code == 200, ready.text
    discovery = (await stack.http.get("/.well-known/openid-configuration")).json()
    assert discovery["issuer"] == URL
    keys = (await stack.http.get(discovery["jwks_uri"].removeprefix(URL))).json()["keys"]
    assert keys

    person: Person = await sign_up(stack, "Smoke Tester")
    org = await new_org(stack, person, f"Smoke {secrets.token_hex(2)}")
    created = await _event("core.org", "core.org.created", {"org_id": org})
    assert created["source"]

    fori = {
        "Authorization": f"Bearer {await stack.service_token('fori-api')}",
        "X-Resana-Org": org,
    }
    body = f"smoke {secrets.token_hex(512)}\n".encode()
    stored = await stack.http.post(
        "/platform/v1/files",
        files={"file": ("smoke.txt", body, "text/plain")},
        data={"purpose": "smoke"},
        headers=fori,
    )
    assert stored.status_code == 201, stored.text
    back = await stack.http.get(
        f"/platform/v1/files/{stored.json()['file_id']}/content", headers=fori
    )
    assert back.status_code == 200, back.text[:300]
    assert back.content == body

    await person.browser.aclose()
