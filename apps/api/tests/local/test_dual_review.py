"""Independent reviewer rules, with the real MCP and application routes on PG."""

from typing import Any

import pytest
from fori_support import ALL, Call
from httpx import AsyncClient
from sqlalchemy import select

from fori_api import clock
from fori_api.models import Offer, ScheduledMessage
from fori_api.models.agents import AgentAction
from fori_api.settings import get_settings

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


@pytest.fixture
def reviewers(monkeypatch: pytest.MonkeyPatch, core: Any, tool: Call) -> dict[str, str]:
    monkeypatch.setenv("FORI_AGENT_APPROVALS_REQUIRED", "2")
    get_settings.cache_clear()
    roles = {"user:admin": "admin", "user:other": "owner"}
    original = core.authz_check

    async def current(**kw: Any) -> bool:
        if kw["subject"] in roles and kw["relation"] != "member":
            return bool(kw["object"] == "org:org_local" and roles[kw["subject"]] == kw["relation"])
        return bool(await original(**kw))

    monkeypatch.setattr(core, "authz_check", current)
    return roles


async def draft(tool: Call, act: Any, shop: Any) -> str:
    person = await shop.person("Sample person")
    act("manager", agent=True)
    drafted = await tool(
        "draft_offer",
        idempotency_key="fresh-draft",
        application_id=person,
        shift_key="morning",
        start_date="2027-01-10",
    )
    return str(drafted["result"]["id"])


async def test_first_review_is_persisted_and_only_a_distinct_current_admin_can_complete_it(
    client: AsyncClient,
    act: Any,
    key: Any,
    tool: Call,
    shop: Any,
    reviewers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    offer = await draft(tool, act, shop)
    held = await tool("withdraw_offer", idempotency_key="withdraw-1", offer_id=offer)
    path = "/v1/agent-actions/" + held["action_id"]
    approval = path + "/approve"
    first, final = {"expected_approvals": 0}, {"expected_approvals": 1}
    assert (await client.post(approval, json=first, headers=key())).status_code == 403
    act("manager")
    assert (await client.post(approval, json=first, headers=key())).status_code == 403
    act("admin", scopes=ALL - {"fori.offers:write"})
    assert (await client.post(approval, json=first, headers=key())).status_code == 403
    act("admin")
    # Even a restart in the default mode cannot weaken this pending request.
    monkeypatch.setenv("FORI_AGENT_APPROVALS_REQUIRED", "1")
    get_settings.cache_clear()
    assert (await client.post(approval, json={}, headers=key())).status_code == 409
    assert (await client.post(approval, json=final, headers=key())).status_code == 409
    receipt = key()
    one = await client.post(approval, json=first, headers=receipt)
    assert one.status_code == 200
    payload = one.json()
    assert payload["status"] == "pending"
    assert (payload["approvals_received"], payload["approvals_required"]) == (1, 2)
    assert payload["approved_by_me"]
    assert payload["decided_at"] is None
    assert payload["result"] is None
    assert "review_fingerprint" not in payload
    assert (await client.post(approval, json=first, headers=receipt)).json() == payload
    async with shop.session() as db:
        row = await db.get(AgentAction, held["action_id"])
        assert row.first_reviewer == "admin"
        assert row.review_fingerprint
        assert (await db.get(Offer, offer)).status == "draft"
    reviewers["user:admin"] = "owner"
    assert (await client.post(approval, json=final, headers=key())).status_code == 409
    act("other")
    listed = (await client.get("/v1/agent-actions")).json()["items"][0]
    assert not listed["approved_by_me"]
    assert listed["review_eligible"]
    assert (await client.post(approval, json=first, headers=key())).status_code == 409
    reviewers["user:admin"] = "viewer"
    assert (await client.post(approval, json=final, headers=key())).status_code == 409
    reviewers["user:admin"] = "admin"
    last = key()
    done = await client.post(approval, json=final, headers=last)
    assert done.status_code == 200
    assert (done.json()["status"], done.json()["approvals_received"]) == ("executed", 2)
    assert (await client.post(approval, json=final, headers=last)).json() == done.json()
    assert (await client.post(approval, json=final, headers=key())).status_code == 409
    async with shop.session() as db:
        assert (await db.get(Offer, offer)).status == "withdrawn"
        row = await db.get(AgentAction, held["action_id"])
        assert row.decided_by == "other"
        assert row.first_reviewer == "admin"
        assert not row.arguments


async def test_mutated_arguments_cannot_be_approved_and_rejection_is_terminal(
    client: AsyncClient,
    act: Any,
    key: Any,
    tool: Call,
    shop: Any,
    reviewers: dict[str, str],
) -> None:
    offer = await draft(tool, act, shop)
    held = await tool("withdraw_offer", idempotency_key="withdraw-1", offer_id=offer)
    path = "/v1/agent-actions/" + held["action_id"]
    act("admin")
    assert (
        await client.post(path + "/approve", json={"expected_approvals": 0}, headers=key())
    ).status_code == 200
    async with shop.session() as db:
        row = await db.get(AgentAction, held["action_id"])
        row.arguments = {**row.arguments, "call": {**row.arguments["call"], "tag": "changed"}}
    act("other")
    second = {"expected_approvals": 1}
    assert (await client.post(path + "/approve", json=second, headers=key())).status_code == 409
    rejected = await client.post(path + "/reject", json={}, headers=key())
    assert rejected.json()["status"] == "rejected"
    assert (await client.post(path + "/approve", json=second, headers=key())).status_code == 409
    async with shop.session() as db:
        assert (await db.get(Offer, offer)).status == "draft"
        assert not (await db.get(AgentAction, held["action_id"])).arguments


async def test_expiry_after_first_review_blocks_the_final_vote(
    client: AsyncClient,
    act: Any,
    key: Any,
    tool: Call,
    shop: Any,
    reviewers: dict[str, str],
) -> None:
    offer = await draft(tool, act, shop)
    held = await tool("withdraw_offer", idempotency_key="expire-draft", offer_id=offer)
    path = "/v1/agent-actions/" + held["action_id"]
    act("admin")
    one = await client.post(path + "/approve", json={"expected_approvals": 0}, headers=key())
    assert one.status_code == 200
    assert one.json()["approvals_received"] == 1
    async with shop.session() as db:
        expires = (await db.get(AgentAction, held["action_id"])).expires_at
    # Keep the request and its signed review unchanged. Expiry is inclusive.
    act("other")
    clock.freeze(expires)
    try:
        two = await client.post(path + "/approve", json={"expected_approvals": 1}, headers=key())
        assert two.status_code == 410
        assert two.json()["type"].endswith("action-expired")
        assert (await client.post(path + "/reject", json={}, headers=key())).status_code == 410
    finally:
        clock.reset()
    async with shop.session() as db:
        action = await db.get(AgentAction, held["action_id"])
        assert action.first_reviewer == "admin"
        assert action.decided_by is None
        assert action.result == {}
        assert (await db.get(Offer, offer)).status == "draft"


@pytest.mark.parametrize("mutate", [True, False])
async def test_offer_revisions_must_match_both_reviews_and_only_queue_once(
    client: AsyncClient,
    act: Any,
    key: Any,
    tool: Call,
    shop: Any,
    reviewers: dict[str, str],
    mutate: bool,
) -> None:
    offer = await draft(tool, act, shop)
    held = await tool(
        "send_offer", idempotency_key="send-offer-1", offer_ids=[offer], channels=["sms"]
    )
    path = "/v1/agent-actions/" + held["action_id"]
    act("admin")
    batch = (await client.get(path)).json()["summary"]["batch_id"]

    async def previews() -> dict[str, str]:
        [row] = (await client.get("/v1/offers", params={"ready": True, "batch_id": batch})).json()
        return {offer: row["review"]["revision"]}

    async def vote(count: int, reviewed: dict[str, str]) -> Any:
        return await client.post(
            path + "/approve",
            json={"expected_approvals": count, "reviewed": reviewed},
            headers=key(),
        )

    original = await previews()
    assert (await vote(0, {})).status_code == 409
    assert (await vote(0, {offer: "old"})).status_code == 409
    assert (await vote(0, original)).json()["status"] == "pending"
    async with shop.session() as db:
        assert (
            await db.scalar(select(ScheduledMessage).where(ScheduledMessage.kind == "offer"))
            is None
        )
        if mutate:
            row = await db.get(Offer, offer)
            row.response_hours += 12
            row.version += 1
    act("other")
    if mutate:
        assert (await vote(1, original)).status_code == 409
        assert (await vote(1, await previews())).status_code == 409
        assert (await client.get(path)).json()["status"] == "pending"
    else:
        assert (await vote(1, original)).json()["status"] == "executed"
        assert (await vote(1, original)).status_code == 409
    async with shop.session() as db:
        messages = (
            await db.scalars(select(ScheduledMessage).where(ScheduledMessage.kind == "offer"))
        ).all()
        assert len(messages) == int(not mutate)


async def test_high_impact_core_allow_still_requires_review_while_deny_stops(
    tool: Call,
    act: Any,
    shop: Any,
    policy: dict[str, str],
    reviewers: dict[str, str],
) -> None:
    offer = await draft(tool, act, shop)
    for verdict, outcome in (("deny", "rejected"), ("allow", "pending_approval")):
        policy["decision"] = verdict
        result = await tool("withdraw_offer", idempotency_key="core-" + verdict, offer_id=offer)
        assert result["status"] == outcome
        async with shop.session() as db:
            row = await db.get(AgentAction, result["action_id"])
            assert not row.first_reviewer
            assert row.approvals_required == (1 if verdict == "deny" else 2)


async def test_default_excludes_the_requester_and_the_original_offer_author(
    client: AsyncClient, act: Any, key: Any, tool: Call, shop: Any, policy: dict[str, str]
) -> None:
    person = await shop.person("Sample person")
    act("admin", agent=True)
    offered = await tool(
        "draft_offer",
        idempotency_key="create-independent",
        application_id=person,
        shift_key="morning",
        start_date="2027-01-10",
    )
    offer = offered["result"]["id"]
    policy["decision"] = "allow"
    act("reviewer1", agent=True)
    held = await tool("withdraw_offer", idempotency_key="withdraw-independent", offer_id=offer)
    assert held["status"] == "pending_approval"
    path = "/v1/agent-actions/" + held["action_id"]
    for actor in ["admin", "reviewer1"]:
        act(actor)
        view = (await client.get(path)).json()
        assert view["approvals_required"] == 2
        assert not view["review_eligible"]
        assert "arguments" not in view
        assert "_review" not in view
        denied = await client.post(path + "/approve", json={"expected_approvals": 0}, headers=key())
        assert denied.status_code == 403
    act("reviewer2")
    vote = await client.post(path + "/approve", json={"expected_approvals": 0}, headers=key())
    assert vote.json()["approvals_received"] == 1
    for actor in ["admin", "reviewer1"]:
        act(actor)
        denied = await client.post(path + "/approve", json={"expected_approvals": 1}, headers=key())
        assert denied.status_code == 403
    async with shop.session() as session:
        assert (await session.get(Offer, offer)).status == "draft"


@pytest.mark.parametrize("changed", [False, True])
async def test_publication_keeps_both_reviews_bound_to_the_same_editor_and_revision(
    client: AsyncClient,
    act: Any,
    key: Any,
    tool: Call,
    shop: Any,
    policy: dict[str, str],
    changed: bool,
) -> None:
    from fori_api.models.hiring import Requisition

    async with shop.session() as session:
        req = await session.get(Requisition, shop.requisition)
        req.created_by = "manager"
        req.review_editors = ["manager_b", "viewer"]
        req.status = "draft"
        req.version += 1
    policy["decision"] = "allow"
    act("admin", agent=True)
    held = await tool(
        "publish_opening",
        idempotency_key="high-impact-public",
        requisition_id=shop.requisition,
        channels=["resana"],
    )
    assert held["status"] == "pending_approval", held
    path = "/v1/agent-actions/" + held["action_id"]
    act("admin")
    assert not (await client.get(path)).json()["review_eligible"]
    assert (
        await client.post(path + "/approve", json={"expected_approvals": 0}, headers=key())
    ).status_code == 403
    act("reviewer1")
    detail = (await client.get(path)).json()
    assert detail["approvals_required"] == 2
    assert "arguments" not in detail
    assert "review_editors" not in detail
    assert "_review" not in detail
    assert "manager_b" not in str(detail)
    first = await client.post(path + "/approve", json={"expected_approvals": 0}, headers=key())
    assert first.json()["status"] == "pending"
    async with shop.session() as session:
        req = await session.get(Requisition, shop.requisition)
        assert req.status == "draft"
        if changed:
            req.title = "Replacement title"
            req.version += 1
    act("reviewer2")
    response = await client.post(path + "/approve", json={"expected_approvals": 1}, headers=key())
    if changed:
        assert response.status_code == 409
        assert (await client.get(path)).json()["status"] == "pending"
    else:
        assert response.status_code == 200, response.text
        assert response.json()["status"] == "executed", response.text


async def test_default_action_impact_preserves_ordinary_approvals() -> None:
    from fori_api.services.action_reviews import requires_two

    for name in [
        "book_interviews",
        "request_voice_screening",
        "reply_to_applicant",
        "invite_to_book",
        "send_apply_link",
    ]:
        assert not requires_two(name, {})
    for name in [
        "publish_opening",
        "post_opening",
        "change_opening",
        "take_down_ad",
        "send_offer",
        "record_start",
        "delete_item",
        "propose_kadr_transfer",
    ]:
        assert requires_two(name, {})
    for kind in ["reject", "offer", "trial"]:
        assert requires_two("decide_application", {"values": {"type": kind}})
    assert not requires_two("decide_application", {"values": {"type": "hold"}})
    assert requires_two("update_many_applications", {"values": {"action": "reject"}})
    assert not requires_two("update_many_applications", {"values": {"action": "invite_to_book"}})
