"""Search, filters and counts cover every row, however a Persian or English word was typed."""

import time
from typing import Any

import pytest
from httpx import AsyncClient

from fori_api.ids import new_id
from fori_api.models import Branch, Requisition
from fori_api.security import Principal

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


async def test_every_branch_need_and_person_is_found(
    client: AsyncClient, shop: Any, caller: dict[str, Principal], tool: Any
) -> None:
    caller["now"] = Principal(
        sub="admin",
        scopes=frozenset(
            {"fori.branches:read", "fori.requisitions:read", "fori.applications:read"}
        ),
        org_id=shop.org,
        token="local",
    )
    async with shop.session() as session:
        for n in range(10_000):
            session.add(
                Branch(
                    id=new_id("brn"),
                    tenant_id=shop.org,
                    code=f"T{n}",
                    public_code=f"pub{n}",
                    name="شعبهٔ نیمه‌شب آریاشهر ۲۴" if n == 0 else f"شعبه {n + 100}",
                    city="كرج" if n == 0 else "تهران",
                    geo={"lat": 35.7, "lng": 51.4},
                    address_text="خیابان اصلی",
                )
            )
        for n in range(130):
            session.add(
                Requisition(
                    id=new_id("req"),
                    tenant_id=shop.org,
                    title="آشپز نیمه‌وقت" if n == 0 else f"انباردار {n}",
                    employment_type="part_time",
                    pay={},
                    shifts=[],
                    status="open",
                    created_by="admin",
                )
            )
    await shop.person("آرش میرزایی")
    for n in range(3):
        await shop.person(f"مهسا {n}")

    async def ask(path: str, **query: Any) -> dict[str, Any]:
        started = time.monotonic()
        answer = await client.get(path, params=query)
        assert answer.status_code == 200, answer.text
        assert time.monotonic() - started < 1, (path, query)
        return dict(answer.json())

    for words in ("اریاشهر", "نيمه شب", "نیمه‌شب کرج", "٢٤ شعبه آریا"):
        found = await ask("/v1/branches", q=words)
        assert (found["total"], found["items"][0]["code"]) == (1, "T0"), words
    # The number is also present in other names (e.g. 124) and codes (T24).
    numeric = 1 + sum("24" in str(n + 100) or "24" in str(n) for n in range(1, 10_000))
    for digits in ("24", "٢٤", "۲۴"):
        assert (await ask("/v1/branches", q=digits))["total"] == numeric
    every = await ask("/v1/branches", limit=50)
    assert (every["total"], len(every["items"])) == (10_003, 50)
    for endpoint in ("/v1/branches", "/v1/requisitions"):
        options: list[str] = []
        cursor = None
        for _ in range(6):
            args: dict[str, str] = {"cursor": cursor} if cursor else {}
            page = await ask(endpoint, limit=20, **args)
            names = [item["id"] for item in page["items"]]
            action = "list_branches" if endpoint.endswith("branches") else "list_requisitions"
            key = "branch_id" if action == "list_branches" else "id"
            agent = await tool(action, limit=20, **args)
            assert [item[key] for item in agent["items"]] == names
            assert agent["total"] == page["total"]
            assert agent["next_cursor"] == page["next_cursor"]
            options.extend(names)
            cursor = page["next_cursor"]
        assert len(set(options)) == len(options) == 120
    for words in ("اشپز", "نيمه وقت", "وقت آشپز"):
        found = await ask("/v1/requisitions", q=words, status="open")
        assert (found["total"], found["items"][0]["title"]) == (1, "آشپز نیمه‌وقت"), words
    assert (await ask("/v1/requisitions", q="آشپز", status="closed"))["total"] == 0
    for words in ("ارش", "ميرزايي", "رزای"):
        assert (await ask("/v1/applications", q=words))["total"] == 1, words
    assert (await ask("/v1/applications", q="مهسا", limit=2))["total"] == 3
    for strange in ("%", "_", "'; --", "\\"):
        for path in ("/v1/branches", "/v1/requisitions", "/v1/applications"):
            assert (await ask(path, q=strange))["total"] == 0, (path, strange)


async def test_workspace_only_lists_assigned_branches(shop: Any, act: Any, tool: Any) -> None:
    act("admin")
    found = await tool("search_records", q="تهران", limit=1)
    assert found["total"] == 3
    (row,) = found["items"]
    assert row["url"].endswith(f"/branches/{row['id']}")
    assert set(row) == {"id", "title", "kind", "note", "url"}
    act("manager")
    assigned = await tool("search_records", q="تهران")
    assert 0 < assigned["total"] < 3
    await shop.person("نازنین محرمانه")
    for private in ("صندوقدار", "نازنین"):
        assert (await tool("search_records", q=private))["total"] == 0
    manager = await tool("list_branches", q="تهران")
    assert {b["branch_id"] for b in manager["items"]} == {
        result["id"] for result in assigned["items"]
    }
    assert (await tool("list_branches", q="افسریه"))["total"] == 0
    act("manager", scopes=frozenset({"fori.applications:read"}))
    assert "error" in await tool("search_records", q="تهران")
    assert "error" in await tool("list_branches")
    assert "error" in await tool("list_requisitions")


async def test_assigned_staff_only_see_their_allocations_and_application_activity(
    shop: Any, act: Any, tool: Any, client: AsyncClient
) -> None:
    here, far = shop.branches["here"], shop.branches["far"]
    shared = await shop.person("آرش میرزایی", prefs=("here", "far"))
    hidden = await shop.person("آرش خصوصی", prefs=("far",))
    included = {shared}
    for n in range(132):
        included.add(await shop.person(f"آرش تست {n}"))
    act("manager")
    own = await client.get("/v1/requisitions", params={"q": "صندوقدار", "status": "open"})
    assert own.status_code == 200, own.text
    (need,) = own.json()["items"]
    assert (need["branches"], need["headcount"]) == (1, 1)
    requested = await tool("list_requisitions", q="صندوقدار", status="open")
    assert requested["items"] == [need]
    params = {
        "status": "on_hold",
        "branch_id": here,
        "requisition_id": shop.requisition,
        "sort": "newest",
        "limit": 21,
    }
    for method in ("rest", "mcp"):
        cursor = None
        seen: list[str] = []
        for _ in range(7):
            query = {**params, **({"cursor": cursor} if cursor else {})}
            start = time.perf_counter()
            if method == "rest":
                answer = await client.get("/v1/applications", params={**query, "q": "ارش"})
                assert answer.status_code == 200, answer.text
                data = answer.json()
                seen.extend(row["id"] for row in data["items"])
            else:
                data = await tool("list_applications", **query)
                assert "آرش" not in str(data)
                seen.extend(row["application_id"] for row in data["items"])
            assert time.perf_counter() - start < 1
            assert data["total"] == 133
            assert far not in str(data)
            assert hidden not in str(data)
            cursor = data["next_cursor"]
            if cursor is None:
                break
        assert cursor is None
        assert set(seen) == included
        assert len(seen) == len(included)
    assert (await client.get("/v1/applications", params={"q": "ارش ميرزايي"})).json()["total"] == 1
    assert (await client.get("/v1/applications", params={"branch_id": far})).status_code == 403
    assert "error" in await tool("list_applications", branch_id=far)
    assert (await client.get("/v1/applications/" + hidden)).status_code == 403
    assert "error" in await tool("get_application", application_id=hidden)
    detail = await client.get("/v1/applications/" + shared)
    assert detail.status_code == 200
    assert far not in detail.text
    item = await tool("get_application", application_id=shared)
    assert item["branch_ids"] == [here]
    assert far not in str(item)
    for endpoint in ("branches", "requisitions", "applications"):
        path = "/v1/" + endpoint
        assert (await client.get(path, params={"q": "absent"})).json()["total"] == 0
        assert (await client.get(path, params={"cursor": "bad-cursor"})).status_code == 400
        assert (await client.get(path, params={"q": "x" * 81})).status_code == 422
    act("manager", scopes=frozenset({"fori.branches:read"}))
    assert (await client.get("/v1/applications")).status_code == 403
    assert "error" in await tool("list_applications")
    act("admin")
    hq = await tool("list_requisitions", status="open")
    assert hq["items"][0]["headcount"] == 3
    assert (await tool("get_application", application_id=shared))["branch_ids"] == [here, far]


async def test_discover_archived_branches_only_within_the_same_assignment(
    client: AsyncClient, shop: Any, act: Any, tool: Any
) -> None:
    here, far = shop.branches["here"], shop.branches["far"]
    async with shop.session() as session:
        for branch in (here, far):
            record = await session.get(Branch, branch)
            assert record is not None
            record.status = "archived"
    act("manager")
    listed = await client.post(
        "/mcp/",
        headers={"authorization": "Bearer x", "accept": "application/json, text/event-stream"},
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
    )
    tools = {row["name"]: row for row in listed.json()["result"]["tools"]}
    entry = tools["list_branches"]
    status = entry["inputSchema"]["properties"]["status"]
    assert status["enum"] == ["active", "archived"]
    assert status["default"] == "active"
    assert "status" not in entry["inputSchema"].get("required", [])
    assert entry["_meta"]["resana/scope"] == "fori.branches:read"
    assert entry["_meta"]["resana/class"] == "read"
    assert "status" not in tools["search_records"]["inputSchema"]["properties"]

    archived = await client.get("/v1/branches", params={"q": "تهران", "status": "archived"})
    assert archived.status_code == 200
    assert [row["id"] for row in archived.json()["items"]] == [here]
    rows = await tool("list_branches", q="تهران", status="archived")
    assert [row["branch_id"] for row in rows["items"]] == [here]
    assert set(rows["items"][0]) == {"name", "code", "city", "district", "region_id", "branch_id"}
    assert far not in str(rows)
    assert "error" in await tool("list_branches", status="invalid")
    assert (await tool("list_branches", q="صادقیه"))["total"] == 0
    assert (await tool("search_records", q="صادقیه"))["total"] == 0
    act("admin")
    active = await tool("list_branches", q="تهران")
    assert active == await tool("list_branches", q="تهران", status="active")
    assert {row["branch_id"] for row in active["items"]} == {shop.branches["near"]}
    found = await tool("list_branches", q="تهران", status="archived")
    assert {row["branch_id"] for row in found["items"]} == {here, far}
    act("manager", scopes=frozenset({"fori.applications:read"}))
    assert "error" in await tool("list_branches", status="archived")
