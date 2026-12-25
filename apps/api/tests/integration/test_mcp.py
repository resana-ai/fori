"""Fori's MCP server with real Resana Core tokens (README "AI and agents", ADR 0012).

No stand-ins: people and agents get their tokens from Core (authorization code with PKCE, a
dynamically registered agent client, RFC 8707 resource binding and the RFC 8693 exchange Core's
gateway does). For every tool: who may call it (scope, branch scope), what it returns (ids, counts
and the rules' reasons, never a name or phone number), that ``outward``/``critical`` tools act
only after a person approves, and that a retried call with the same key acts once.
"""

import asyncio
import json
import secrets
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from fori_api.db import system_session
from fori_api.mcp.tools import CATALOG
from fori_api.models.agents import AgentAction, VoiceScreening
from fori_api.models.candidates import Application
from fori_api.models.platform import OutboxEvent
from fori_api.services import messaging
from fori_api.settings import get_settings
from fori_common.cloudevents import loads

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

MANIFEST = Path(__file__).resolve().parents[4] / "deploy" / "resana" / "product.yaml"
SCOPES = " ".join(
    [
        "openid",
        "profile",
        "fori.profile:read",
        "fori.branches:read",
        "fori.requisitions:read",
        "fori.openings:read",
        "fori.requisitions:write",
        "fori.publications:write",
        "fori.reports:read",
        "fori.slots:read",
        "fori.slots:write",
        "fori.applications:read",
        "fori.applications:write",
        "fori.offers:write",
    ]
)
PAY = {"min": 150_000_000, "max": 160_000_000, "period": "monthly", "insurance": True}
SHIFT = [{"name": "صبح", "weekdays": [0, 1, 2, 3, 4], "start": "08:00", "end": "14:00"}]


def key() -> str:
    return f"k-{secrets.token_hex(8)}"


class Mcp:
    """An MCP client of ``/mcp`` (Streamable HTTP, JSON) with a Core token."""

    def __init__(self, app: Any, people: Any) -> None:
        self.app = app
        self.people = people

    def user(self, who: str, scope: str = SCOPES) -> str:
        return str(self.people.core.token(self.people.core.people[who], scope))

    def agent(self, who: str, scope: str = SCOPES, resource: str | None = None) -> str:
        person = self.people.core.people[who]
        return str(self.people.core.token(person, scope, agent=True, resource=resource))

    async def post(
        self, body: dict[str, Any], token: str | None, org: str | None = "org_test"
    ) -> httpx.Response:
        headers = {
            "accept": "application/json, text/event-stream",
            "content-type": "application/json",
        }
        if token:
            headers["authorization"] = f"Bearer {token}"
        if org:
            headers["x-resana-org"] = self.people.org(org)
        async with AsyncClient(transport=ASGITransport(app=self.app), base_url="http://test") as h:
            return await h.post("/mcp/", headers=headers, json=body)

    async def call(
        self, token: str, name: str, org: str | None = "org_test", **arguments: Any
    ) -> dict[str, Any]:
        response = await self.post(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            },
            token,
            org,
        )
        assert response.status_code == 200, response.text
        result: dict[str, Any] = response.json()["result"]
        return result

    async def ok(self, token: str, name: str, **arguments: Any) -> dict[str, Any]:
        result = await self.call(token, name, **arguments)
        assert not result.get("isError"), result
        return dict(result["structuredContent"])

    async def error(self, token: str, name: str, **arguments: Any) -> str:
        result = await self.call(token, name, **arguments)
        assert result.get("isError"), result
        return str(result["content"][0]["text"])


@pytest.fixture
def mcp(app: Any, people: Any) -> Mcp:
    return Mcp(app, people)


async def outbox(app: Any, kind: str) -> list[dict[str, Any]]:
    async with system_session(app.state.sessionmaker) as session:
        rows = (await session.scalars(select(OutboxEvent).order_by(OutboxEvent.created_at))).all()
    return [e for e in (loads(r.payload) for r in rows) if e["type"] == kind]


async def approve(client: AsyncClient, h: Any, action_id: str, **extra: Any) -> httpx.Response:
    return await client.post(f"/v1/agent-actions/{action_id}/approve", json=extra, headers=h.key())


async def dual_approve(
    client: AsyncClient, h: Any, as_user: Callable[..., Any], pending: dict[str, Any]
) -> dict[str, Any]:
    as_user("usr_review1")
    action_id = pending["action_id"]
    extra: dict[str, Any] = {}
    if batch := pending["summary"].get("batch_id"):
        previews = await h.ok(
            await client.get("/v1/offers", params={"batch_id": batch, "ready": True})
        )
        extra["reviewed"] = {item["id"]: item["review"]["revision"] for item in previews}
    first = await h.ok(await approve(client, h, action_id, expected_approvals=0, **extra))
    assert first["status"] == "pending"
    assert first["approvals_received"] == 1
    as_user("usr_review2")
    final: dict[str, Any] = await h.ok(
        await approve(client, h, action_id, expected_approvals=1, **extra)
    )
    return final


# --- authorization: Core is the authorization server of /mcp ---------------------------------


async def test_mcp_sends_clients_to_core_for_a_token(app: Any, people: Any, mcp: Mcp) -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        meta = (await http.get("/.well-known/oauth-protected-resource/mcp")).json()
        assert meta["resource"] == people.core.fori_mcp_url
        assert meta["authorization_servers"] == [people.core.url]
        assert {"fori.offers:write", "fori.slots:write"} <= set(meta["scopes_supported"])
        assert (await http.get("/.well-known/oauth-protected-resource")).json() == meta
    as_server = await asyncio.to_thread(
        httpx.get, f"{people.core.url}/.well-known/oauth-authorization-server", timeout=10
    )
    assert as_server.status_code == 200, "the metadata names a real authorization server"

    listing = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    bare = await mcp.post(listing, None)
    assert bare.status_code == 401
    assert bare.headers["www-authenticate"] == (
        'Bearer resource_metadata="http://test/.well-known/oauth-protected-resource/mcp"'
    )
    forged = await mcp.post(listing, "not-a-core-token")
    assert forged.status_code == 401
    assert 'error="invalid_token"' in forged.headers["www-authenticate"]
    other_audience = people.core.service_token("pazira-api", "platform")
    assert (await mcp.post(listing, other_audience)).status_code == 401


async def test_every_tool_has_a_class_a_scope_hints_and_schemas(people: Any, mcp: Mcp) -> None:
    listed = await mcp.post(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, mcp.user("usr_admin")
    )
    tools = {t["name"]: t for t in listed.json()["result"]["tools"]}
    manifest = yaml.safe_load(MANIFEST.read_text())
    assert set(tools) == set(CATALOG) == set(manifest["tools"])
    declared = {s["name"]: s for s in manifest["scopes"]}
    for name, entry in CATALOG.items():
        tool, hints = tools[name], tools[name]["annotations"]
        assert manifest["tools"][name] == entry.authority.value
        assert tool["_meta"]["resana/class"] == entry.authority.value
        assert tool["outputSchema"]["type"] == "object"
        assert hints["readOnlyHint"] is (entry.authority.value == "read")
        assert hints["destructiveHint"] is (entry.authority.value == "critical")
        assert hints["openWorldHint"] is (entry.authority.value in ("outward", "critical"))
        # Core sends the Idempotency-Key header; the assistant is not asked to invent one
        assert "idempotency_key" not in tool["inputSchema"].get("properties", {})
        if entry.scope:
            assert declared[entry.scope].get("agent") is True, f"{entry.scope} is for agents"
    pending = tools["publish_opening"]["outputSchema"]["properties"]
    assert set(pending) >= {"status", "action_id", "review_url", "expires_at"}


async def test_core_exchanged_and_resource_bound_tokens_are_accepted(
    app: Any, people: Any, mcp: Mcp, world: dict[str, Any], client: AsyncClient, h: Any
) -> None:
    agent = mcp.agent("usr_admin")
    org = people.org("org_test")
    # Core's MCP gateway trades the agent's token for one for Fori (aud fori, act = Core)
    delegated = people.core.exchange(agent, audience="fori", org_id=org)
    openings = await mcp.call(delegated, "list_branch_openings", org=None)
    assert not openings.get("isError"), openings
    assert len(openings["structuredContent"]["items"]) == 2
    other = await mcp.call(delegated, "list_branch_openings", org="org_other")
    assert "forbidden" in other["content"][0]["text"], "the org the token was exchanged for"
    pending = await mcp.call(
        delegated,
        "publish_opening",
        org=None,
        idempotency_key=key(),
        requisition_id=world["requisition_id"],
    )
    assert "invalid-transition" in pending["content"][0]["text"], "the requisition is open"

    # an MCP client talking to Fori directly asks Core for a token bound to this resource
    bound = mcp.agent("usr_admin", resource=mcp.people.core.fori_mcp_url)
    assert (await mcp.ok(bound, "list_branch_openings"))["items"]


# --- read ----------------------------------------------------------------------------------


async def test_reading_tools_are_scoped_paginated_and_explain_the_rules(
    mcp: Mcp, world: dict[str, Any], client: AsyncClient, h: Any
) -> None:
    eligible = await h.apply_to(client, world, phone="09128880001", name="مهدیس رضایی")
    too_few = await h.apply_to(client, world, phone="09128880002", name="کاوه نادری", coverage=1)
    admin = mcp.user("usr_admin")

    openings = await mcp.ok(admin, "list_branch_openings")
    assert {o["opening_id"] for o in openings["items"]} == set(world["openings"].values())
    first = await mcp.ok(admin, "list_branch_openings", limit=1)
    assert len(first["items"]) == 1
    assert first["next_cursor"]
    second = await mcp.ok(admin, "list_branch_openings", limit=1, cursor=first["next_cursor"])
    assert second["items"][0]["opening_id"] != first["items"][0]["opening_id"]
    assert "validation" in (await mcp.error(admin, "list_branch_openings", limit=500)).lower()

    funnel = await mcp.ok(admin, "get_branch_funnel", branch_id=world["a"])
    assert funnel["stages"]["applied"] == 2
    assert "validation-error" in await mcp.error(admin, "get_branch_funnel")

    slots = await mcp.ok(
        admin, "list_slots", branch_ids=[world["a"]], kind="group_interview", only_free=True
    )
    assert slots["items"]
    assert all(s["free"] > 0 for s in slots["items"])
    paged = await mcp.ok(admin, "list_slots", limit=2)
    assert len(paged["items"]) == 2
    assert paged["next_cursor"] == "2"
    assert {s["branch_id"] for s in (await mcp.ok(admin, "list_slots", limit=100))["items"]} == {
        world["a"],
        world["b"],
    }

    listed = await mcp.ok(admin, "list_applications", requisition_id=world["requisition_id"])
    by_id = {a["application_id"]: a for a in listed["items"]}
    assert by_id[eligible["application_id"]]["status"] == "eligible"
    assert by_id[too_few["application_id"]]["status"] == "not_eligible"
    why = by_id[too_few["application_id"]]["reasons"]
    assert {r["rule_type"] for r in why} == {"shift_coverage"}
    assert all("۳" in r["reason"] for r in why), "the reason the applicant saw"
    one = await mcp.ok(admin, "get_application", application_id=too_few["application_id"])
    assert one["answers"]["shift_coverage"] == 1
    assert one["reasons"] == why
    everything = str(listed) + str(one)
    for private in ("مهدیس", "کاوه", "8880001", "8880002", "۸۸۸۰۰۰۱"):
        assert private not in everything, "no names or phone numbers through MCP"

    manager = mcp.user("usr_manager")
    mine = await mcp.ok(manager, "list_branch_openings")
    assert [o["opening_id"] for o in mine["items"]] == [world["openings"][world["a"]]]
    assert "branch-scope-denied" in await mcp.error(
        manager, "get_branch_funnel", branch_id=world["b"]
    )
    lead = mcp.user("usr_lead")
    assert "forbidden" in await mcp.error(lead, "list_branch_openings")
    narrow = mcp.user("usr_admin", "openid profile fori.slots:read")
    assert "insufficient-scope" in await mcp.error(narrow, "list_branch_openings")
    assert "not-found" in await mcp.error(admin, "get_application", application_id="app_none")


# --- write ---------------------------------------------------------------------------------


async def test_write_tools_act_at_once_and_once_per_key(
    mcp: Mcp, world: dict[str, Any], client: AsyncClient, h: Any
) -> None:
    agent = mcp.agent("usr_admin")
    same = key()
    arguments = {
        "idempotency_key": same,
        "title": "بسته‌بند",
        "employment_type": "seasonal",
        "pay": PAY,
        "allocations": [{"branch_id": world["a"], "headcount": 3}],
        "shifts": SHIFT,
    }
    created = await mcp.ok(agent, "create_opening", **arguments)
    assert created["status"] == "draft"
    assert created["console_url"].endswith(created["requisition_id"])
    assert await mcp.ok(agent, "create_opening", **arguments) == created, "a retry acts once"
    reused = await mcp.error(agent, "create_opening", **{**arguments, "title": "انباردار"})
    assert "idempotency-key-reused" in reused
    listed = await h.ok(await client.get("/v1/requisitions", params={"status": "draft"}))
    assert sum(r["title"] == "بسته‌بند" for r in listed["items"]) == 1

    biased = await mcp.ok(
        agent,
        "create_opening",
        idempotency_key=key(),
        title="فروشنده‌ی خانم",
        employment_type="part_time",
        pay={
            "min_toman": 15_000_000,
            "max_toman": 16_000_000,
            "period": "monthly",
            "insurance": True,
        },
        allocations=[{"branch_id": world["a"], "headcount": 1}],
        shifts=SHIFT,
    )
    assert any(f["severity"] == "block" for f in biased["lint_findings"])
    assert biased["pay_in_words"]["fa"] == "۱۵ تا ۱۶ میلیون تومان در ماه، با بیمه"
    kept = await h.ok(await client.get(f"/v1/requisitions/{biased['requisition_id']}"))
    assert kept["pay"]["min"]["amount"] == 150_000_000
    assert kept["pay"]["max"]["amount"] == 160_000_000
    assert kept["pay"]["warning"] is None
    for wrong in ({"min_toman": 15}, {"min_toman": 1_500_000_000}):
        said = await mcp.error(
            agent,
            "create_opening",
            idempotency_key=key(),
            title="بسته‌بند",
            employment_type="part_time",
            pay={**wrong, "period": "monthly", "insurance": True},
            allocations=[{"branch_id": world["a"], "headcount": 1}],
            shifts=SHIFT,
        )
        assert "send 15" in said
    assert "validation-error" in await mcp.error(
        agent,
        "create_opening",
        idempotency_key=key(),
        employment_type="part_time",
        pay=PAY,
        allocations=[{"branch_id": world["a"], "headcount": 1}],
    )
    assert "forbidden" in await mcp.error(
        mcp.agent("usr_manager"),
        "create_opening",
        idempotency_key=key(),
        title="x y",
        employment_type="part_time",
        pay=PAY,
        allocations=[{"branch_id": world["a"], "headcount": 1}],
    )

    # bulk screening with the requisition's explainable rules
    keeps = await h.apply_to(client, world, phone="09128880011", coverage=6)
    drops = await h.apply_to(client, world, phone="09128880012", coverage=4)
    rid = world["requisition_id"]
    current = await client.get(f"/v1/requisitions/{rid}/rules")
    await h.ok(
        await client.put(
            f"/v1/requisitions/{rid}/rules",
            json={"rules": [{"type": "shift_coverage", "params": {"min_per_week": 5}}]},
            headers={"If-Match": current.headers["etag"]},
        )
    )
    dry = await mcp.ok(
        agent, "screen_applications", idempotency_key=key(), requisition_id=rid, dry_run=True
    )
    assert (dry["evaluated"], dry["changed"], dry["to_not_eligible"]) == (2, 1, 1)
    [change] = dry["changes"]
    assert change["application_id"] == drops["application_id"]
    assert (change["from_status"], change["to_status"]) == ("eligible", "not_eligible")
    assert {r["rule_type"] for r in change["reasons"]} == {"shift_coverage"}
    detail = await h.ok(await client.get(f"/v1/applications/{drops['application_id']}"))
    assert detail["status"] == "eligible", "a dry run saves nothing"
    real = await mcp.ok(agent, "screen_applications", idempotency_key=key(), requisition_id=rid)
    assert real["changed"] == 1
    detail = await h.ok(await client.get(f"/v1/applications/{drops['application_id']}"))
    assert detail["status"] == "not_eligible"
    kept = await h.ok(await client.get(f"/v1/applications/{keeps['application_id']}"))
    assert kept["status"] == "eligible"
    assert "forbidden" in await mcp.error(
        mcp.agent("usr_manager"), "screen_applications", idempotency_key=key(), requisition_id=rid
    )


# --- outward ------------------------------------------------------------------------------


async def test_publishing_waits_for_a_person_whoever_asks(
    app: Any,
    people: Any,
    mcp: Mcp,
    world: dict[str, Any],
    client: AsyncClient,
    as_user: Callable[..., Any],
    h: Any,
) -> None:
    agent = mcp.agent("usr_admin")
    created = await mcp.ok(
        agent,
        "create_opening",
        idempotency_key=key(),
        title="بسته‌بند",
        employment_type="seasonal",
        pay=PAY,
        allocations=[{"branch_id": world["a"], "headcount": 3}],
        shifts=SHIFT,
    )
    rid = created["requisition_id"]
    asked = key()
    pending = await mcp.ok(
        agent, "publish_opening", idempotency_key=asked, requisition_id=rid, channels=["resana"]
    )
    assert pending["status"] == "pending_approval"
    assert pending["authority"] == "outward"
    assert pending["review_url"].endswith(pending["action_id"])
    assert pending["summary"]["branch_ids"] == [world["a"]]
    assert pending["summary"]["pay"] == "۱۵ تا ۱۶ میلیون تومان در ماه، با بیمه"
    again = await mcp.ok(
        agent, "publish_opening", idempotency_key=asked, requisition_id=rid, channels=["resana"]
    )
    assert again["action_id"] == pending["action_id"], "a retried call asks once"
    requisition = await h.ok(await client.get(f"/v1/requisitions/{rid}"))
    assert requisition["status"] == "draft", "nothing is published while a person decides"
    by_hand = await mcp.ok(
        mcp.user("usr_admin"), "publish_opening", idempotency_key=key(), requisition_id=rid
    )
    assert by_hand["status"] == "pending_approval", "outward waits even for a person's own call"
    assert "not-found" in await mcp.error(
        agent, "publish_opening", idempotency_key=key(), requisition_id="req_none"
    )
    assert "validation-error" in await mcp.error(
        agent,
        "publish_opening",
        idempotency_key=key(),
        requisition_id=rid,
        branch_ids=[world["b"]],
    )

    # the branch manager sees it but cannot publish (that is a region manager's call)
    as_user("usr_manager")
    queue = await h.ok(await client.get("/v1/agent-actions"))
    assert pending["action_id"] in {a["action_id"] for a in queue["items"]}
    denied = await approve(client, h, pending["action_id"])
    assert denied.status_code == 403
    as_user("usr_manager_b")
    assert (await client.get(f"/v1/agent-actions/{pending['action_id']}")).status_code == 404
    as_user("usr_admin", agent="assistant")
    robot = await approve(client, h, pending["action_id"])
    assert robot.status_code == 403
    assert robot.json()["code"] == "human_action_required"

    as_user("usr_admin")
    assert (await approve(client, h, pending["action_id"], expected_approvals=0)).status_code == 403
    approved = await dual_approve(client, h, as_user, pending)
    assert approved["status"] == "executed"
    assert approved["decided_by"] == people.uid("usr_review2")
    assert {p["channel"] for p in approved["result"]["publications"]} == {"resana"}
    assert (await h.ok(await client.get(f"/v1/requisitions/{rid}")))["status"] == "open"
    seen = await mcp.ok(agent, "get_agent_action", action_id=pending["action_id"])
    assert (seen["status"], seen["result"]) == ("executed", approved["result"])
    assert seen["requested_by"]["type"] == "agent"
    twice = await approve(client, h, pending["action_id"])
    assert twice.status_code == 409

    stale = await approve(client, h, by_hand["action_id"], expected_approvals=0)
    assert stale.status_code == 409
    assert stale.json()["code"] == "list_changed"
    await h.ok(
        await client.post(
            f"/v1/agent-actions/{by_hand['action_id']}/reject", json={}, headers=h.key()
        )
    )
    decided = await outbox(app, "fori.agent_action.decided")
    assert {(e["data"]["action_id"], e["data"]["status"]) for e in decided} == {
        (pending["action_id"], "executed"),
        (by_hand["action_id"], "rejected"),
    }

    other = await mcp.ok(
        agent,
        "create_opening",
        idempotency_key=key(),
        title="انباردار",
        employment_type="seasonal",
        pay=PAY,
        allocations=[{"branch_id": world["b"], "headcount": 1}],
        shifts=SHIFT,
    )
    held = await mcp.ok(
        agent, "publish_opening", idempotency_key=key(), requisition_id=other["requisition_id"]
    )
    rejected = await h.ok(
        await client.post(
            f"/v1/agent-actions/{held['action_id']}/reject",
            json={"note": "هنوز زود است"},
            headers=h.key(),
        )
    )
    assert rejected["status"] == "rejected"
    assert (await mcp.ok(agent, "get_agent_action", action_id=held["action_id"]))[
        "decision_note"
    ] == "هنوز زود است"
    draft = await h.ok(await client.get(f"/v1/requisitions/{other['requisition_id']}"))
    assert draft["status"] == "draft"
    history = await h.ok(await client.get("/v1/agent-actions", params={"status": "rejected"}))
    assert {a["action_id"] for a in history["items"]} == {held["action_id"], by_hand["action_id"]}


async def test_booking_interviews_after_a_person_approves(
    mcp: Mcp, world: dict[str, Any], client: AsyncClient, as_user: Callable[..., Any], h: Any
) -> None:
    person = await h.apply_to(client, world, phone="09128880021")
    only_b = await h.apply_to(client, world, phone="09128880022", branches=[world["b"]])
    slot_a = next(s for s in person["slots"] if s["branch_id"] == world["a"])
    agent = mcp.agent("usr_manager")
    assert "not-eligible" in await mcp.error(
        mcp.agent("usr_admin"),
        "book_interviews",
        idempotency_key=key(),
        bookings=[{"application_id": only_b["application_id"], "slot_id": slot_a["slot_id"]}],
    )
    assert "validation-error" in await mcp.error(
        agent,
        "book_interviews",
        idempotency_key=key(),
        bookings=[{"application_id": person["application_id"], "slot_id": slot_a["slot_id"]}] * 2,
    )
    pending = await mcp.ok(
        agent,
        "book_interviews",
        idempotency_key=key(),
        bookings=[{"application_id": person["application_id"], "slot_id": slot_a["slot_id"]}],
    )
    assert pending["summary"]["count"] == 1
    detail = await h.ok(await client.get(f"/v1/applications/{person['application_id']}"))
    assert detail["status"] == "eligible", "nobody is booked or texted before approval"

    as_user("usr_manager")
    approved = await h.ok(await approve(client, h, pending["action_id"]))
    assert approved["status"] == "executed"
    [booked] = approved["result"]["booked"]
    assert booked["slot_id"] == slot_a["slot_id"]
    assert approved["result"]["skipped"] == []
    detail = await h.ok(await client.get(f"/v1/applications/{person['application_id']}"))
    assert detail["status"] == "booked"
    assert detail["bookings"][0]["id"] == booked["booking_id"]
    assert "active-booking-exists" in await mcp.error(
        agent,
        "book_interviews",
        idempotency_key=key(),
        bookings=[{"application_id": person["application_id"], "slot_id": slot_a["slot_id"]}],
    )


async def test_voice_screening_fills_only_what_is_missing(
    app: Any,
    people: Any,
    mcp: Mcp,
    world: dict[str, Any],
    client: AsyncClient,
    as_user: Callable[..., Any],
    h: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rid = world["requisition_id"]
    current = await client.get(f"/v1/requisitions/{rid}/rules")
    await h.ok(
        await client.put(
            f"/v1/requisitions/{rid}/rules",
            json={
                "rules": [
                    {"type": "shift_coverage", "params": {"min_per_week": 3}},
                    {"type": "document_declared", "params": {"doc_type": "health_card"}},
                ]
            },
            headers={"If-Match": current.headers["etag"]},
        )
    )
    person = await h.apply_to(client, world, phone="09128880031")
    assert person["status"] == "needs_review", "the health card question was not answered"
    agent = mcp.agent("usr_manager")
    arguments = {"idempotency_key": key(), "application_id": person["application_id"]}
    off = await mcp.error(agent, "request_voice_screening", **arguments)
    assert "integration-unavailable" in off

    monkeypatch.setenv("FORI_VOICE_SCREENING", "true")
    monkeypatch.setenv("FORI_LEGACY_CORE_INTEGRATIONS", "true")
    get_settings.cache_clear()
    pending = await mcp.ok(agent, "request_voice_screening", **arguments)
    assert pending["summary"]["question_ids"] == ["document:health_card"]
    as_user("usr_manager")
    approved = await h.ok(await approve(client, h, pending["action_id"]))
    assert approved["status"] == "executed"
    screening_id = approved["result"]["screening_id"]
    [requested] = await outbox(app, "fori.voice_screening.requested")
    assert requested["data"]["screening_id"] == screening_id
    assert [q["question_id"] for q in requested["data"]["questions"]] == ["document:health_card"]
    assert "phone" not in str(requested["data"])
    assert "invalid-transition" in await mcp.error(
        agent,
        "request_voice_screening",
        idempotency_key=key(),
        application_id=person["application_id"],
    )

    # Resana's realtime layer answers with core.realtime.screening.completed
    # (contracts/events/consumed/); Core does not produce it yet, so the answer side is untested
    async with system_session(app.state.sessionmaker) as session:
        row = await session.get(VoiceScreening, screening_id)
        assert row is not None
        assert row.status == "requested"


async def test_kadr_hand_over_needs_kadr_and_the_applicants_consent(
    mcp: Mcp, world: dict[str, Any], client: AsyncClient, h: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    person = await h.apply_to(client, world, phone="09128880041")
    hq = mcp.agent("usr_hq")
    arguments = {"idempotency_key": key(), "application_id": person["application_id"]}
    assert "integration-unavailable" in await mcp.error(hq, "propose_kadr_transfer", **arguments)
    rest = await client.post(
        f"/v1/applications/{person['application_id']}/kadr-transfer", headers=h.key()
    )
    assert rest.status_code == 409
    monkeypatch.setenv("FORI_KADR_API_URL", "http://kadr-api:8000")
    get_settings.cache_clear()
    assert "consent-required" in await mcp.error(hq, "propose_kadr_transfer", **arguments)
    assert "forbidden" in await mcp.error(
        mcp.agent("usr_manager"), "propose_kadr_transfer", **arguments
    )


# --- critical -------------------------------------------------------------------------------


async def test_offers_and_day_one_are_sent_and_recorded_by_a_person(
    app: Any,
    people: Any,
    mcp: Mcp,
    world: dict[str, Any],
    client: AsyncClient,
    as_user: Callable[..., Any],
    h: Any,
) -> None:
    phone = "09128880051"
    person = await h.interviewed(client, as_user, world, phone)
    as_user("usr_manager")
    decision = await h.ok(
        await client.post(
            f"/v1/applications/{person['id']}/decisions", json={"type": "offer"}, headers=h.key()
        ),
        201,
    )
    offer_id = decision["draft_offer_id"]
    agent = mcp.agent("usr_manager")
    drafts = await mcp.ok(agent, "list_offers", status="draft")
    assert [o["offer_id"] for o in drafts["items"]] == [offer_id]
    assert "branch-scope-denied" in await mcp.error(
        mcp.agent("usr_manager_b"),
        "send_offer",
        idempotency_key=key(),
        offer_ids=[offer_id],
        channels=["sms"],
    )
    assert "not-found" in await mcp.error(
        agent, "send_offer", idempotency_key=key(), offer_ids=["ofr_none"], channels=["sms"]
    )
    pending = await mcp.ok(
        agent, "send_offer", idempotency_key=key(), offer_ids=[offer_id, offer_id], channels=["sms"]
    )
    assert pending["authority"] == "critical"
    assert pending["summary"]["count"] == 1
    offer = await h.ok(await client.get(f"/v1/offers/{offer_id}"))
    assert offer["status"] == "draft", "an agent never sends an offer"
    assert offer["batch_id"] == pending["summary"]["batch_id"]

    sent = await dual_approve(client, h, as_user, pending)
    assert sent["status"] == "executed"
    assert [s["offer_id"] for s in sent["result"]["sent"]] == [offer_id]
    assert sent["result"]["sent_by"] == people.uid("usr_review2")
    assert "invalid-transition" in await mcp.error(
        agent, "send_offer", idempotency_key=key(), offer_ids=[offer_id], channels=["sms"]
    )

    # the applicant accepts on their phone: Fori records the hire with Core for onboarding
    await messaging.dispatch_due(app.state.sessionmaker, app.state.platform)
    token = str(h.sent_link(phone, "/o/"))
    proof = await h.verified_phone(client, phone)
    device = await h.ok(
        await client.post(
            f"/v1/public/device-verifications?token={token}",
            json={"otp_verification": proof},
            headers=h.key(),
        ),
        201,
    )
    accepted = await h.ok(
        await client.post(
            f"/v1/public/offers/{token}/accept",
            headers={"X-Fori-Device": device["device_token"], **h.key()},
        )
    )
    assert accepted["status"] == "accepted"
    [hired] = await outbox(app, "fori.candidate.hired")
    assert hired["data"]["hire_ref"] == {"product": "fori", "ref_id": person["id"]}
    # the company also uses Pazira, which reads the hire Fori recorded
    people.core.set_installed(
        people.org("org_test"), people.core.people["usr_admin"], installed=True, product="pazira"
    )
    pazira = people.core.service_token("pazira-api", "platform")
    record = await asyncio.to_thread(
        httpx.get,
        f"{people.core.platform_url}/products/fori/hires/{person['id']}",
        headers={"Authorization": f"Bearer {pazira}", "X-Resana-Org": people.org("org_test")},
        timeout=10,
    )
    assert record.status_code == 200, record.text
    assert record.json()["mobile"].endswith(phone[-7:])
    assert record.json()["position_title"] == "صندوقدار"

    # day one, recorded by a person
    asked = await mcp.ok(
        agent, "record_start", idempotency_key=key(), offer_id=offer_id, started=True
    )
    assert asked["authority"] == "critical"
    assert (await h.ok(await client.get(f"/v1/offers/{offer_id}")))["start_status"] == "pending"
    recorded = await dual_approve(client, h, as_user, asked)
    assert recorded["result"] == {"offer_id": offer_id, "start_status": "started"}
    [started] = await outbox(app, "fori.candidate.started")
    assert started["data"]["outcome"] == "started"
    assert "invalid-transition" in await mcp.error(
        agent, "record_start", idempotency_key=key(), offer_id=offer_id, started=True
    )
    async with system_session(app.state.sessionmaker) as session:
        actions = (await session.scalars(select(AgentAction))).all()
    assert {(a.tool, a.status, a.agent is not None) for a in actions} == {
        ("send_offer", "executed", True),
        ("record_start", "executed", True),
    }


# --- reports, branches and requisitions (read), pause and import (write), post (outward) ------


async def test_branches_requisitions_and_reports_are_read_without_names(
    mcp: Mcp, world: dict[str, Any], client: AsyncClient, h: Any
) -> None:
    await h.apply_to(client, world, phone="09128880007", name="مهدیس رضایی")
    admin = mcp.user("usr_admin")

    branches = (await mcp.ok(admin, "list_branches"))["items"]
    assert {b["branch_id"] for b in branches} == {world["a"], world["b"]}
    assert set(branches[0]) == {"branch_id", "code", "name", "city", "district", "region_id"}
    named = await mcp.ok(admin, "list_branches", q=branches[0]["code"])
    assert [b["branch_id"] for b in named["items"]] == [branches[0]["branch_id"]]
    manager = mcp.user("usr_manager")
    managed = (await mcp.ok(manager, "list_branches"))["items"]
    assert [b["branch_id"] for b in managed] == [world["a"]]

    needs = await mcp.ok(admin, "list_requisitions", status="open")
    assert [r["id"] for r in needs["items"]] == [world["requisition_id"]]
    assert needs["items"][0]["branches"] == 2
    assert needs["items"][0]["headcount"] >= 2
    assert (await mcp.ok(admin, "list_requisitions", q="هیچ‌چیز"))["items"] == []

    home = await mcp.ok(admin, "get_dashboard_summary")
    assert home
    one = await mcp.ok(admin, "get_dashboard_summary", branch_id=world["a"])
    assert set(one) == set(home)
    health = await mcp.ok(admin, "get_branch_health")
    board = await mcp.ok(admin, "get_staffing_board")
    assert {c["branch_id"] for c in board["cells"]} == {world["a"], world["b"]}
    seat = next(c for c in board["cells"] if c["branch_id"] == world["a"])
    assert (seat["headcount"], seat["gap"], seat["in_progress"], seat["risk"]) == (
        1,
        1,
        1,
        "on_track",
    )
    assert next(c for c in board["cells"] if c["branch_id"] == world["b"])["risk"] == "empty"
    assert board["totals"]["gap"] == 3
    short = await mcp.ok(admin, "get_staffing_board", branch_id=world["b"], only_short=True)
    assert [b["id"] for b in short["branches"]] == [world["b"]]
    attendance = await mcp.ok(admin, "get_attendance_report", branch_id=world["a"])
    channels = await mcp.ok(admin, "get_channel_report", requisition_id=world["requisition_id"])
    speed = await mcp.ok(admin, "get_time_to_hire", branch_id=world["a"])
    for private in ("مهدیس", "8880007"):
        assert private not in str([health, board, attendance, channels, speed, needs, home])

    # a branch manager sees only the branch's own numbers, a shift lead no requisitions
    assert "branch-scope-denied" in await mcp.error(
        manager, "get_dashboard_summary", branch_id=world["b"]
    )
    assert "branch-scope-denied" in await mcp.error(
        manager, "get_staffing_board", branch_id=world["b"]
    )
    own = await mcp.ok(manager, "get_staffing_board")
    assert [b["id"] for b in own["branches"]] == [world["a"]]
    assert "forbidden" in await mcp.error(mcp.user("usr_lead"), "list_requisitions")
    narrow = mcp.user("usr_admin", "openid profile fori.slots:read")
    for tool in (
        "list_branches",
        "list_requisitions",
        "get_dashboard_summary",
        "get_staffing_board",
        "get_time_to_hire",
    ):
        assert "insufficient-scope" in await mcp.error(narrow, tool)


async def test_an_ad_is_paused_once_per_key_and_only_in_the_callers_branches(
    mcp: Mcp, world: dict[str, Any], client: AsyncClient, h: Any
) -> None:
    admin = mcp.agent("usr_admin")
    opening = world["openings"][world["a"]]
    asked = key()
    paused = await mcp.ok(admin, "pause_opening", idempotency_key=asked, opening_id=opening)
    assert (paused["opening_id"], paused["status"]) == (opening, "paused")
    assert await mcp.ok(admin, "pause_opening", idempotency_key=asked, opening_id=opening) == paused
    assert "invalid-transition" in await mcp.error(
        admin, "pause_opening", idempotency_key=key(), opening_id=opening
    )
    still_open = await mcp.ok(admin, "list_branch_openings", status="open")
    assert opening not in {o["opening_id"] for o in still_open["items"]}

    manager = mcp.agent("usr_manager")
    assert "branch-scope-denied" in await mcp.error(
        manager, "pause_opening", idempotency_key=key(), opening_id=world["openings"][world["b"]]
    )
    narrow = mcp.agent("usr_admin", "openid profile fori.slots:read")
    assert "insufficient-scope" in await mcp.error(
        narrow, "pause_opening", idempotency_key=key(), opening_id=opening
    )


PAGE = "https://divar.ir/my-divar/my-posts/AbCd123/applicants/7"


async def test_an_applicant_read_from_a_board_page_waits_for_review_once(
    app: Any,
    mcp: Mcp,
    world: dict[str, Any],
    client: AsyncClient,
    channels: Any,
    h: Any,
) -> None:
    agent = mcp.agent("usr_manager")
    opening_id = world["openings"][world["a"]]
    found = {"name": "مهدی کریمی", "phone": "0912 888 0101", "note": "در دیوار پیام داده بود"}
    source = {"provider": "divar", "url": PAGE}
    sent = len(channels.sent)

    async def bring(**changes: Any) -> dict[str, Any]:
        arguments = {"opening_id": opening_id, "applicant": found, "source": source, **changes}
        return await mcp.call(agent, "import_applicant", idempotency_key=key(), **arguments)

    first = await bring()
    assert not first.get("isError"), first
    made = first["structuredContent"]
    assert made["created"] is True
    assert made["application_status"] == "needs_review"
    assert "status" not in made, "a top-level status is read by Core's gateway as a control word"
    assert made["application_id"].startswith("app_")
    assert "مهدی" not in str(first)
    assert "0912" not in str(first)

    again = await bring()
    assert again["structuredContent"] == {**made, "created": False}
    other_page = await bring(source={"provider": "divar", "url": f"{PAGE}?again=1"})
    assert other_page["structuredContent"]["application_id"] == made["application_id"]
    assert other_page["structuredContent"]["created"] is False
    renamed = await bring(applicant={"name": "کس دیگری", "phone": "0912 888 0202"})
    assert renamed["structuredContent"]["application_id"] == made["application_id"]
    assert len(channels.sent) == sent, "nothing is sent to an imported person"

    application = await h.ok(await client.get(f"/v1/applications/{made['application_id']}"))
    assert application["status"] == "needs_review"
    assert application["name"] == "مهدی کریمی"
    assert [n["body"] for n in application["notes"]] == ["در دیوار پیام داده بود"]
    async with system_session(app.state.sessionmaker) as session:
        row = await session.get(Application, made["application_id"])
        assert row is not None
        assert row.source_channel == "board"
        assert row.needs_human_check is True
        assert {"imported", "from:divar"} <= set(row.labels)
        assert sum(label.startswith("src:") for label in row.labels) == 2
        assert PAGE not in json.dumps(row.labels)
        publication_id = row.publication_id
    opening = await h.ok(await client.get(f"/v1/openings/{opening_id}"))
    guided = next(p for p in opening["publications"] if p["channel"] == "guided_manual")
    assert publication_id == guided["id"]
    received = [
        e
        for e in await outbox(app, "fori.application.received")
        if e["data"]["application_id"] == made["application_id"]
    ]
    assert len(received) == 1
    assert received[0]["data"]["eligibility"] == "needs_review"
    assert received[0]["data"]["source"] == {"channel": "board", "publication_id": guided["id"]}
    assert "مهدی" not in json.dumps(received, ensure_ascii=False)

    no_phone = await bring(applicant={"name": "بی‌شماره"})
    assert no_phone["isError"]
    assert "validation-error" in no_phone["content"][0]["text"]
    foreign = await bring(
        applicant={"name": "خارجی", "phone": "+14155550100"},
        source={"provider": "divar", "url": f"{PAGE}/8"},
    )
    assert "not-iranian-mobile" in foreign["content"][0]["text"]
    assert "not-found" in (await bring(opening_id="opn_missing"))["content"][0]["text"]
    bad_source = await bring(source={"provider": "divar", "url": "javascript:alert(1)"})
    assert bad_source["isError"]
    elsewhere = await mcp.call(
        mcp.agent("usr_manager_b"),
        "import_applicant",
        idempotency_key=key(),
        opening_id=opening_id,
        applicant={"name": "رضا نادری", "phone": "0912 888 0303"},
        source={"provider": "divar", "url": f"{PAGE}/9"},
    )
    assert elsewhere["isError"]
    narrow = mcp.agent("usr_manager", "openid profile fori.openings:read")
    assert "insufficient-scope" in await mcp.error(
        narrow,
        "import_applicant",
        idempotency_key=key(),
        opening_id=opening_id,
        **{"applicant": found, "source": source},
    )
    assert "forbidden" in await mcp.error(
        mcp.agent("usr_viewer"),
        "import_applicant",
        idempotency_key=key(),
        opening_id=opening_id,
        applicant=found,
        source=source,
    )


async def test_posting_an_ad_on_more_channels_waits_for_a_person(
    app: Any,
    mcp: Mcp,
    world: dict[str, Any],
    client: AsyncClient,
    as_user: Callable[..., Any],
    h: Any,
) -> None:
    agent = mcp.agent("usr_admin")
    opening = world["openings"][world["a"]]
    asked = key()
    pending = await mcp.ok(
        agent,
        "post_opening",
        idempotency_key=asked,
        opening_id=opening,
        channels=[{"channel": "jobinja"}, {"channel": "qr"}],
    )
    assert pending["status"] == "pending_approval"
    assert pending["summary"]["channels"] == ["board:jobinja", "qr"]
    assert pending["summary"]["branch_ids"] == [world["a"]]
    again = await mcp.ok(
        agent,
        "post_opening",
        idempotency_key=asked,
        opening_id=opening,
        channels=[{"channel": "jobinja"}, {"channel": "qr"}],
    )
    assert again["action_id"] == pending["action_id"], "a retried call asks once"
    assert "validation-error" in await mcp.error(
        agent,
        "post_opening",
        idempotency_key=key(),
        opening_id=opening,
        channels=[{"channel": "myspace"}],
    )
    assert "not-found" in await mcp.error(
        agent,
        "post_opening",
        idempotency_key=key(),
        opening_id="opn_missing",
        channels=[{"channel": "qr"}],
    )
    assert "forbidden" in await mcp.error(
        mcp.agent("usr_manager"),
        "post_opening",
        idempotency_key=key(),
        opening_id=opening,
        channels=[{"channel": "qr"}],
    )
    before = await h.ok(await client.get(f"/v1/openings/{opening}"))
    assert "board:jobinja" not in {p["channel"] for p in before["publications"]}

    as_user("usr_admin")
    approved = await dual_approve(client, h, as_user, pending)
    assert approved["status"] == "executed"
    posted = {p["channel"]: p for p in approved["result"]["publications"]}
    assert set(posted) == {"board:jobinja", "qr"}
    # Core v2 cannot post to a job board: a person finishes it with the guided text pack
    assert (posted["board:jobinja"]["mode"], posted["board:jobinja"]["status"]) == (
        "guided_manual",
        "awaiting_manual",
    )
    assert posted["qr"]["status"] == "live"
    after = await h.ok(await client.get(f"/v1/openings/{opening}"))
    assert {"board:jobinja", "qr"} <= {p["channel"] for p in after["publications"]}
