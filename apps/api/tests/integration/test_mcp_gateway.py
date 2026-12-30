"""Fori's tools through Resana Core's MCP gateway, end to end and with nothing stood in.

An MCP client (the official SDK client, as Claude or an IDE uses it) registers itself at Core
(RFC 7591), signs the person in with the authorization-code flow through Core's real sign-in and
consent pages, and calls ``fori.*`` tools at Core's ``/mcp``. Core exchanges the person's token for
one for Fori (RFC 8693: ``aud`` fori, ``act`` = Core and the agent) and calls Fori's ``/mcp``, which
runs here on a real port Core reaches (the ``mcp.url`` of deploy/resana/product.yaml). An outward
tool waits for Core approval. High-impact publication also needs two independent Fori reviews
on the original revision before a single publication.
"""

import asyncio
import html
import re
import socket
from collections.abc import AsyncIterator, Callable
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import httpx2
import pytest
import uvicorn
from fastapi import FastAPI
from httpx import AsyncClient
from mcp import Client
from mcp.client.auth import OAuthClientProvider
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.auth import (
    AuthorizationCodeResult,
    OAuthClientInformationFull,
    OAuthClientMetadata,
    OAuthToken,
)
from mcp.types import CallToolResult

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


class Storage:
    """Where the MCP client keeps its registration and tokens (in memory, for one test)."""

    def __init__(self) -> None:
        self.tokens: OAuthToken | None = None
        self.client: OAuthClientInformationFull | None = None

    async def get_tokens(self) -> OAuthToken | None:
        return self.tokens

    async def set_tokens(self, tokens: OAuthToken) -> None:
        self.tokens = tokens

    async def get_client_info(self) -> OAuthClientInformationFull | None:
        return self.client

    async def set_client_info(self, client_info: OAuthClientInformationFull) -> None:
        self.client = client_info


class Browser:
    """The person's browser, signed in to Core: opens the authorization URL, allows the client on
    the consent page and reads the code from the redirect to the client's loopback address."""

    def __init__(self, person: Any) -> None:
        self.person = person
        self.result: AuthorizationCodeResult | None = None

    def _open(self, url: str) -> None:
        page = self.person.browser.get(url)
        if page.status_code == 200:
            csrf = re.search(r'name="csrf" value="([^"]+)"', page.text)
            query = re.search(r'name="query" value="([^"]+)"', page.text)
            assert csrf, page.text[:500]
            assert query, page.text[:500]
            page = self.person.browser.post(
                "/oauth/consent",
                data={
                    "csrf": csrf.group(1),
                    "query": html.unescape(query.group(1)),
                    "decision": "allow",
                },
            )
        assert page.status_code in (302, 303), page.text[:500]
        params = parse_qs(urlparse(page.headers["location"]).query)
        self.result = AuthorizationCodeResult(
            code=params["code"][0], state=params["state"][0], iss=params.get("iss", [None])[0]
        )

    async def open(self, url: str) -> None:
        await asyncio.to_thread(self._open, url)

    async def callback(self) -> AuthorizationCodeResult:
        assert self.result is not None
        return self.result


def _loopback_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def mcp_client(core: Any, person: Any, http: httpx2.AsyncClient) -> Client:
    """The agent's MCP client over ``http``, which the caller opens and closes (the SDK leaves a
    client it is given open)."""
    browser = Browser(person)
    provider = OAuthClientProvider(
        server_url=f"{core.url}/mcp",
        client_metadata=OAuthClientMetadata(
            client_name="Hiring desk assistant",
            redirect_uris=[f"http://127.0.0.1:{_loopback_port()}/callback"],
            grant_types=["authorization_code", "refresh_token"],
            response_types=["code"],
            token_endpoint_auth_method="none",
            scope="openid profile",
        ),
        storage=Storage(),
        redirect_handler=browser.open,
        callback_handler=browser.callback,
    )
    http.auth = provider
    return Client(streamable_http_client(f"{core.url}/mcp", http_client=http), cache=None)


def body(result: CallToolResult) -> Any:
    assert not result.is_error, result
    assert result.structured_content is not None, result
    return result.structured_content


@pytest.fixture
async def served(app: FastAPI, people: Any) -> AsyncIterator[None]:
    """Fori's API on the port Core's manifest points at, in this event loop (its database
    connections belong to it)."""
    server = uvicorn.Server(
        uvicorn.Config(
            app,
            host="0.0.0.0",  # noqa: S104 - Core's container reaches the test machine via host-gateway
            port=people.core.fori_port,
            lifespan="off",
            log_level="warning",
        )
    )
    task = asyncio.create_task(server.serve())
    while not server.started:
        assert not task.done(), "Fori's API did not start"
        await asyncio.sleep(0.05)
    try:
        yield
    finally:
        server.should_exit = True
        await task


async def test_core_gateway_calls_fori_tools_and_an_approved_outward_call_runs_once(
    served: None,
    people: Any,
    client: AsyncClient,
    as_user: Callable[..., Any],
    world: dict[str, Any],
    h: Any,
) -> None:
    core = people.core
    owner = core.people["usr_admin"]
    org = people.org("org_test")
    draft = await h.ok(
        await client.post(
            "/v1/requisitions",
            json={
                "title": "انباردار",
                "description": "چیدمان قفسه‌ها و تحویل بار.",
                "employment_type": "full_time",
                "pay": {
                    "min": 150_000_000,
                    "max": 170_000_000,
                    "period": "monthly",
                    "insurance": True,
                },
                "shifts": [
                    {
                        "key": "morning",
                        "name": "صبح",
                        "weekdays": [0, 1, 2, 3, 4, 5],
                        "start": "07:00",
                        "end": "15:00",
                    }
                ],
                "required_documents": ["national_id_card"],
                "allocations": [{"branch_id": world["a"], "headcount": 2}],
                "channels": ["qr"],
            },
            headers=h.key(),
        ),
        201,
    )

    async with (
        httpx2.AsyncClient(timeout=httpx2.Timeout(60)) as http,
        mcp_client(core, owner, http) as agent,
    ):
        listed = {t.name: t for t in (await agent.list_tools()).tools}
        assert {f"fori.{name}" for name in ("list_branch_openings", "publish_opening")} <= set(
            listed
        )
        publish = listed["fori.publish_opening"]
        assert publish.annotations is not None
        assert publish.annotations.open_world_hint is True
        assert "[class: outward]" in (publish.description or "")
        assert listed["fori.send_offer"].annotations.destructive_hint is True  # type: ignore[union-attr]

        # a read runs at once, with the person's rights in the organisation the token is for
        openings = body(await agent.call_tool("fori.list_branch_openings", {}))
        assert world["requisition_id"] in {o["requisition_id"] for o in openings["items"]}

        # outward: Core asks a person first and does not call Fori yet
        arguments = {"idempotency_key": h.key()["Idempotency-Key"], "requisition_id": draft["id"]}
        pending = body(await agent.call_tool("fori.publish_opening", arguments))
        assert pending["status"] == "pending_approval"
        approval_id = pending["approval_id"]
        unchanged = await h.ok(await client.get(f"/v1/requisitions/{draft['id']}"))
        assert unchanged["status"] == "draft"

        auth = {
            "Authorization": f"Bearer {core.token(owner, 'openid profile')}",
            "X-Resana-Org": org,
        }
        async with httpx.AsyncClient(base_url=core.platform_url, timeout=10) as platform:
            seen = (await platform.get(f"/approvals/{approval_id}", headers=auth)).json()
            assert seen["action"] == "fori.publish_opening"
            assert seen["payload"]["requisition_id"] == draft["id"]
            decided = await platform.post(
                f"/approvals/{approval_id}/decision", json={"decision": "approve"}, headers=auth
            )
            assert decided.status_code == 200, decided.text

            held = body(await agent.call_tool("fori.publish_opening", arguments))
            assert held["status"] == "pending_approval", held
            path = "/v1/agent-actions/" + held["action_id"]

            async def review(actor: str, count: int) -> httpx.Response:
                as_user(actor)
                return await client.post(
                    path + "/approve", json={"expected_approvals": count}, headers=h.key()
                )

            # Core's grant does not count as a product review. The editor cannot vote.
            assert (await review("usr_admin", 0)).status_code == 403
            first = await h.ok(await review("usr_review1", 0))
            assert first["status"] == "pending"
            assert first["approvals_required"] == 2
            assert first["approvals_received"] == 1
            assert (await review("usr_review1", 1)).status_code == 409
            unchanged = await h.ok(await client.get(f"/v1/requisitions/{draft['id']}"))
            assert unchanged["status"] == "draft"
            done = await h.ok(await review("usr_review2", 1))
            assert done["status"] == "executed", done
            assert done["approvals_received"] == 2
            assert (await review("usr_review2", 1)).status_code == 409
            published = await h.ok(await client.get(f"/v1/requisitions/{draft['id']}"))
            assert published["status"] == "open"

            outcome = (await platform.get(f"/approvals/{approval_id}", headers=auth)).json()
            assert outcome["outcome"] == "executed"

        # the same call again is a new request: it waits for a person again
        again = body(await agent.call_tool("fori.publish_opening", arguments))
        assert again["status"] == "pending_approval"
        assert again["approval_id"] != approval_id

    # Fori kept the action with the agent and the approval behind it
    as_user("usr_admin")
    actions = await h.ok(
        await client.get(
            "/v1/agent-actions", params={"tool": "publish_opening", "status": "executed"}
        )
    )
    executed = [a for a in actions["items"] if a["summary"]["requisition_id"] == draft["id"]]
    assert len(executed) == 1, "the approved call ran exactly once"
    assert executed[0]["requested_by"]["agent"], "on behalf of the agent run"
