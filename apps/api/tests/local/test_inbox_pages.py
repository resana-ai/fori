from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient

from fori_api import clock
from fori_api.ids import new_id
from fori_api.models import InboxMessage, InboxThread

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


async def test_search_older_conversations_without_losing_scope_or_repeating_newer_threads(
    client: AsyncClient, shop: Any, act: Any, tool: Any
) -> None:
    now = clock.now()
    here, far = (shop.branches[key] for key in ("here", "far"))
    person = await shop.person("مینا آزمایشی")
    outside = await shop.person("مهدی خصوصی", prefs=("far",))

    def thread(branch: str, *, status: str = "open", overdue: bool = True) -> InboxThread:
        return InboxThread(
            id=new_id("thr"),
            tenant_id=shop.org,
            branch_id=branch,
            application_id=person if branch == here else outside,
            channel="web",
            last_message_at=now,
            status=status,
            sla_due_at=now + timedelta(hours=-1 if overdue else 2),
        )

    here_rows = [thread(here) for _ in range(213)]
    secret = thread(far)
    ordered = sorted((row.id for row in here_rows), reverse=True)
    async with shop.session() as session:
        session.add_all(
            [*here_rows, secret, thread(here, status="answered"), thread(here, overdue=False)]
        )
        await session.flush()
        for index, body in enumerate(("old preview", "new preview")):
            session.add(
                InboxMessage(
                    id=f"imsg_preview_{index}",
                    tenant_id=shop.org,
                    thread_id=ordered[-1],
                    direction="in",
                    body=body,
                    created_at=now,
                )
            )
    act("manager")
    params = {"status": "overdue", "q": "صادقيه تهران"}
    first = await client.get("/v1/inbox", params=params)
    assert first.status_code == 200
    assert first.headers["x-total-count"] == "213"
    assert [row["id"] for row in first.json()] == ordered[:200]
    cursor = first.headers["x-next-cursor"]
    assert cursor
    async with shop.session() as session:
        newer = thread(here)
        newer.last_message_at = now + timedelta(seconds=20)
        session.add(newer)
    rest = await client.get("/v1/inbox", params={**params, "cursor": cursor})
    assert [row["id"] for row in rest.json()] == ordered[200:]
    assert rest.headers["x-total-count"] == "214"
    assert "x-next-cursor" not in rest.headers
    assert rest.json()[-1]["preview"] == "new preview"
    assert all(row["overdue"] and row["branch"]["id"] == here for row in rest.json())
    detail = (await client.get("/v1/inbox/" + ordered[-1])).json()
    assert [row["body"] for row in detail["messages"]] == ["old preview", "new preview"]
    for selector in ({"branch_id": far}, {"q": "افسریه"}, {"q": "مینا"}, {"q": "preview"}):
        empty = await client.get("/v1/inbox", params={"status": "all", **selector})
        assert empty.json() == []
        assert empty.headers["x-total-count"] == "0"
        assert "x-next-cursor" not in empty.headers
    default = await client.get("/v1/inbox")
    assert default.headers["x-total-count"] == "215"
    assert len(default.json()) == 200
    answered = await client.get("/v1/inbox", params={"status": "answered", "q": "HERE"})
    assert len(answered.json()) == 1
    assert not answered.json()[0]["overdue"]
    act("manager", agent=True)
    result = await tool("list_conversations", **params, cursor=cursor)
    assert result["total"] == 214
    assert result["next_cursor"] is None
    assert "more" not in result
    assert [item["id"] for item in result["items"]] == ordered[200:]
    assert all("first_name" not in item for item in result["items"])
    prior = await tool("list_conversations", **params, rows_from=182, limit=99)
    assert [item["id"] for item in prior["items"]] == ordered[180:200]
    assert prior["next_cursor"] == cursor
    assert (await tool("list_conversations", branch_id=far))["total"] == 0
    act("manager_b")
    restricted = await client.get("/v1/inbox", params={"status": "overdue"})
    assert [row["id"] for row in restricted.json()] == [secret.id]
    act("admin")
    all_rows = await client.get("/v1/inbox", params={"status": "all", "q": "تهران"})
    assert all_rows.headers["x-total-count"] == "217"
    act("manager", scopes=frozenset({"fori.branches:read"}))
    assert (await client.get("/v1/inbox", params=params)).status_code == 403
    assert "error" in await tool("list_conversations", **params)


async def test_inbox_filter_boundaries(client: AsyncClient, shop: Any, act: Any) -> None:
    act("admin")
    assert (await client.get("/v1/inbox?cursor=invalid")).status_code == 400
    invalid: tuple[dict[str, str | int], ...] = (
        {"q": "x" * 81},
        {"status": "mystery"},
        {"cursor": "invalid", "rows_from": 5},
        {"limit": 0},
        {"limit": 201},
        {"rows_from": -2},
    )
    for query in invalid:
        assert (await client.get("/v1/inbox", params=query)).status_code == 422
