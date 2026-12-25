"""The assistant can change a single delivery setting without clearing the rest."""

import asyncio
from typing import Any

import pytest
from httpx import AsyncClient

pytestmark = [pytest.mark.integration, pytest.mark.anyio]
PATH = "/v1/me/preferences"


async def test_agent_changes_only_requested_topic_and_can_restore_it(
    act: Any, client: AsyncClient, shop: Any, tool: Any
) -> None:
    act("admin")
    initial = {
        "default_branch_id": shop.branches["near"],
        "notifications": {"walk_in": ["sms", "email"], "inbox": ["in_app"]},
    }
    assert (await client.put(PATH, json=initial)).status_code == 200
    act("admin", agent=True)
    for channel in ("push", "in_app"):
        result = await tool(
            "set_my_preferences", key="agent-test-" + channel, notifications={"inbox": [channel]}
        )
        assert result.get("status") == "done", result.get("error")
        assert (await client.get(PATH)).json() == {
            **initial,
            "notifications": {**initial["notifications"], "inbox": [channel]},
        }
    assert (await client.get(PATH)).json() == initial
    for empty in ({}, {"not_a_topic": ["push"]}):
        refused = await tool(
            "set_my_preferences", key=f"bad-topic-{len(empty)}", notifications=empty
        )
        assert "error" in refused
        assert (await client.get(PATH)).json() == initial


async def test_parallel_topic_edits_keep_defaults_and_do_not_replace_each_other(
    act: Any, shop: Any, client: AsyncClient
) -> None:
    act("admin")
    before = (await client.get(PATH)).json()
    updates = {"inbox": ["email"], "walk_in": []}
    results = await asyncio.gather(
        *(
            client.put(PATH, params={"merge": "true"}, json={"notifications": {key: value}})
            for key, value in updates.items()
        )
    )
    assert [x.status_code for x in results] == [200, 200]
    assert (await client.get(PATH)).json() == {
        **before,
        "notifications": {**before["notifications"], **updates},
    }
    act("manager")
    assert (await client.get(PATH)).json()["notifications"] == before["notifications"]


async def test_merge_does_not_turn_bad_input_into_a_reset(
    act: Any, shop: Any, client: AsyncClient
) -> None:
    act("admin")
    values = {"default_branch_id": shop.branches["here"], "notifications": {"inbox": ["sms"]}}
    assert (await client.put(PATH, json=values)).status_code == 200
    invalid: tuple[dict[str, object], ...] = (
        {},
        {"notifications": {}},
        {"notifications": {"inbox": ["broken"]}},
    )
    for bad in invalid:
        assert (await client.put(PATH, params={"merge": "true"}, json=bad)).status_code == 422
    assert (await client.get(PATH)).json() == values
    # The regular PUT request still replaces the full set.
    replacement = {"notifications": {"walk_in": ["push"]}, "default_branch_id": None}
    assert (await client.put(PATH, json=replacement)).json() == replacement
    assert (await client.get(PATH)).json() == replacement
