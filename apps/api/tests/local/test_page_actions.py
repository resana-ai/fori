"""What the console can do, an assistant can do: one that acts, one refused, one that waits."""

from datetime import timedelta
from typing import Any

import pytest
from fori_support import ALL, Call
from httpx import AsyncClient
from sqlalchemy import func, select

from fori_api import clock
from fori_api.errors import Problem
from fori_api.models import Application, Branch, Offer
from fori_api.models.agents import AgentAction
from fori_api.security import Principal

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


async def kept(shop: Any, action_id: str) -> AgentAction:
    async with shop.session() as session:
        row: AgentAction = await session.get(AgentAction, action_id)
        return row


async def test_reading_gives_ids_and_the_page_but_no_name(tool: Call, act: Any, shop: Any) -> None:
    sara = await shop.person("سارا کریمی")
    act("manager", agent=True)
    read = await tool("get_application_timeline", application_id=sara)
    assert read["items"][0]["kind"] == "applied"
    assert read["page"].endswith(f"/applications/{sara}")
    assert "سارا" not in str(read)
    act("manager", agent=True, scopes=ALL - {"fori.applications:read"})
    assert (
        "insufficient-scope"
        in (await tool("get_application_timeline", application_id=sara))["error"]
    )


async def test_a_write_acts_once_and_keeps_the_rules_of_the_page(
    tool: Call, act: Any, shop: Any
) -> None:
    sara = await shop.person("سارا کریمی")
    act("manager", agent=True)
    asked = {"application_id": sara, "shift_key": "morning", "start_date": "2027-01-10"}
    first = await tool("draft_offer", idempotency_key="draft-0001", **asked)
    again = await tool("draft_offer", idempotency_key="draft-0001", **asked)
    assert first["status"] == "done", first
    assert again["result"]["id"] == first["result"]["id"]
    act("manager_b", agent=True)
    assert "error" in await tool("draft_offer", idempotency_key="draft-0002", **asked), (
        "not their branch"
    )
    async with shop.session() as session:
        assert await session.scalar(select(func.count()).select_from(Offer)) == 1


async def test_an_outward_action_waits_and_a_no_changes_nothing(
    tool: Call, act: Any, shop: Any, client: AsyncClient, key: Any
) -> None:
    sara = await shop.person("سارا کریمی")
    act("manager", agent=True)
    drafted = await tool(
        "draft_offer",
        idempotency_key="draft-0003",
        application_id=sara,
        shift_key="morning",
        start_date="2027-01-10",
    )
    offer_id = drafted["result"]["id"]

    async def status() -> str:
        async with shop.session() as session:
            return str((await session.get(Offer, offer_id)).status)

    before = await status()
    held = await tool("withdraw_offer", idempotency_key="take-0001", offer_id=offer_id)
    assert held["status"] == "pending_approval", held
    assert held["review_url"].endswith(f"/agent-actions/{held['action_id']}")
    assert await status() == before, "nothing happened yet"
    path = f"/v1/agent-actions/{held['action_id']}"
    by_agent = await client.post(f"{path}/approve", json={}, headers=key())
    assert by_agent.status_code == 403, "an agent cannot say yes to itself"
    act("manager")
    listed = (await client.get("/v1/agent-actions")).json()["items"]
    assert [i["action_id"] for i in listed] == [held["action_id"]]
    assert (await client.post(f"{path}/reject", json={}, headers=key())).status_code == 403
    act("admin")
    assert (await client.post(f"{path}/reject", json={}, headers=key())).json()[
        "status"
    ] == "rejected"
    assert await status() == before, "a no changes nothing"
    assert (await client.post(f"{path}/approve", json={}, headers=key())).status_code == 409
    assert await status() == before

    act("manager", agent=True)
    held = await tool("withdraw_offer", idempotency_key="take-0002", offer_id=offer_id)
    approval = f"/v1/agent-actions/{held['action_id']}/approve"
    act("admin")
    first = await client.post(approval, json={"expected_approvals": 0}, headers=key())
    assert first.json()["status"] == "pending"
    assert await status() == before
    act("reviewer1")
    done = await client.post(approval, json={"expected_approvals": 1}, headers=key())
    assert done.json()["status"] == "executed", done.text
    assert await status() == "withdrawn"
    assert (await kept(shop, held["action_id"])).arguments == {}


async def test_approved_offer_withdrawal_needs_local_review_and_denial_is_final(
    tool: Call, act: Any, shop: Any, policy: dict[str, str]
) -> None:
    sara = await shop.person("سارا کریمی")
    act("manager", agent=True)
    drafted = await tool(
        "draft_offer",
        idempotency_key="draft-0004",
        application_id=sara,
        shift_key="morning",
        start_date="2027-01-10",
    )
    offer_id = drafted["result"]["id"]
    policy["decision"] = "deny"
    refused = await tool("withdraw_offer", idempotency_key="take-0003", offer_id=offer_id)
    assert refused["status"] == "rejected"
    async with shop.session() as session:
        assert (await session.get(Offer, offer_id)).status != "withdrawn"
    policy["decision"] = "allow"
    ran = await tool("withdraw_offer", idempotency_key="take-0004", offer_id=offer_id)
    assert ran["status"] == "pending_approval", ran
    action = await kept(shop, ran["action_id"])
    assert action.approvals_required == 2
    assert not action.first_reviewer
    async with shop.session() as session:
        assert (await session.get(Offer, offer_id)).status == "draft"


async def test_a_decision_about_a_person_is_only_ever_made_by_a_person(
    tool: Call, act: Any, shop: Any, client: AsyncClient, key: Any, policy: dict[str, str]
) -> None:
    sara = await shop.person("سارا کریمی", status="interviewed")
    policy["decision"] = "allow"
    act("manager", agent=True)
    held = await tool(
        "decide_application",
        idempotency_key="decide-0001",
        application_id=sara,
        type="hold",
        note="Ask again next week",
    )
    assert held["status"] == "pending_approval", held
    async with shop.session() as session:
        assert (await session.get(Application, sara)).status == "interviewed"
    row = await kept(shop, held["action_id"])
    assert (row.status, row.decided_by) == ("pending", None)
    act("manager")
    path = f"/v1/agent-actions/{held['action_id']}"
    seen = (await client.get(path)).json()
    assert seen["summary"]["values"]["type"] == "hold"
    done = await client.post(f"{path}/approve", json={}, headers=key())
    assert done.json()["status"] == "executed", done.text


async def test_a_yes_gives_no_right_the_person_lacks(
    tool: Call, act: Any, shop: Any, client: AsyncClient, key: Any
) -> None:
    act("manager", agent=True)
    held = await tool(
        "create_branch",
        idempotency_key="branch-0001",
        code="NEW",
        name="شعبه‌ی تازه",
        city="تهران",
        address_text="تهران، خیابان ولیعصر",
    )
    assert held["status"] == "pending_approval", held
    path = f"/v1/agent-actions/{held['action_id']}/approve"
    act("manager_b")
    assert (await client.post(path, json={}, headers=key())).status_code == 404, "not theirs to see"
    act("manager")
    assert (await client.post(path, json={}, headers=key())).status_code == 403
    assert (await kept(shop, held["action_id"])).status == "pending"

    async def there() -> int:
        async with shop.session() as session:
            return int(
                await session.scalar(
                    select(func.count()).select_from(Branch).where(Branch.code == "NEW")
                )
                or 0
            )

    assert await there() == 0
    act("admin")
    done = await client.post(path, json={}, headers=key())
    assert done.json()["status"] == "executed", done.text
    assert await there() == 1


async def test_a_phone_number_is_masked_and_forgotten(
    tool: Call, act: Any, shop: Any, client: AsyncClient, key: Any
) -> None:
    act("manager", agent=True)
    held = await tool(
        "send_apply_link",
        idempotency_key="link-0001",
        phone="09121112233",
        opening_id=shop.openings["here"],
    )
    assert held["summary"]["values"]["phone"] == "•••2233"
    assert "09121112233" not in str(held)
    act("manager")
    path = f"/v1/agent-actions/{held['action_id']}"
    assert "1112233" not in (await client.get(path)).text
    await client.post(f"{path}/reject", json={}, headers=key())
    assert (await kept(shop, held["action_id"])).arguments == {}


async def test_two_people_cannot_start_the_same_request(act: Any, shop: Any) -> None:
    from fori_api.access import Access
    from fori_api.services.agent_actions import claim

    now = clock.now()
    row = AgentAction(
        status="pending", arguments={"call": {"path": "/x"}}, expires_at=now + timedelta(hours=1)
    )
    who = Access(Principal(sub="manager", scopes=ALL, org_id="org_local"), *(frozenset(),) * 5)
    assert claim(row, who, note=None) == {"path": "/x"}
    with pytest.raises(Problem):
        claim(row, who, note=None)
    row.decided_at = now - timedelta(minutes=6)
    assert claim(row, who, note=None) == {"path": "/x"}, "the process that held it is gone"


async def test_resana_is_asked_about_the_arguments_as_they_arrived(
    tool: Call, act: Any, shop: Any, checks: list[dict[str, Any]]
) -> None:
    """Without Fori's defaults, or a call a person approved would be asked again for ever."""
    sara = await shop.person("سارا کریمی")
    act("manager", agent=True)
    mirrored = {
        "idempotency_key": "docs-0001",
        "application_id": sara,
        "doc_types": ["health_card"],
        "due_days": 5,
    }
    await tool("request_documents", **mirrored)
    drafted = await tool(
        "draft_offer",
        idempotency_key="draft-0005",
        application_id=sara,
        shift_key="morning",
        start_date="2027-01-10",
    )
    own = {
        "idempotency_key": "send-0001",
        "offer_ids": [drafted["result"]["id"]],
        "channels": ["sms"],
    }
    assert (await tool("send_offer", **own))["status"] == "pending_approval"
    assert [(c["action"], c["arguments"], c["run_id"]) for c in checks] == [
        ("request_documents", mirrored, "run_1"),
        ("send_offer", own, "run_1"),
    ]
