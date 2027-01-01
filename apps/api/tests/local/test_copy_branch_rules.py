from typing import Any

import pytest
from httpx import AsyncClient, Response

from fori_api.concurrency import etag

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


def ok(response: Response, expected: int = 200) -> dict[str, Any]:
    assert response.status_code == expected, response.text
    return dict(response.json())


async def test_duplicate_keeps_only_scopes_of_copied_openings(
    client: AsyncClient, shop: Any, act: Any, key: Any
) -> None:
    act("admin")
    source = f"/v1/requisitions/{shop.requisition}"
    current = ok(await client.get(source))
    ok(
        await client.put(
            f"{source}/rules",
            json={"rules": []},
            headers={"If-Match": etag(current["rule_set_version"])},
        )
    )
    original = await client.get(f"{source}/rules")
    assert original.status_code == 200, original.text
    archived, kept = shop.branches["near"], shop.branches["here"]
    rules = [
        {
            "type": "experience_declared",
            "params": {"min_band": "1_3y"},
            "branch_ids": [archived, kept],
        },
        {
            "type": "shift_coverage",
            "params": {"min_per_week": 5},
            "branch_ids": [archived],
        },
        {"type": "document_declared", "params": {"doc_type": "health_card"}},
    ]
    saved = ok(
        await client.put(
            f"{source}/rules",
            json={"rules": rules, "ordering": ["applied_at", "shift_overlap"]},
            headers={"If-Match": original.headers["etag"]},
        )
    )
    ok(await client.post(f"{source}/close", headers=key()))
    ok(await client.post(f"/v1/branches/{archived}/archive", headers=key()))

    draft = ok(await client.post(f"{source}/duplicate", headers=key()), 201)
    assert {opening["branch_id"] for opening in draft["openings"]} == {kept, shop.branches["far"]}
    endpoint = f"/v1/requisitions/{draft['id']}/rules"
    response = await client.get(endpoint)
    copied = ok(response)
    by_type = {r["type"]: r for r in copied["rules"]}
    assert by_type["experience_declared"]["branch_ids"] == [kept]
    assert "shift_coverage" not in by_type
    assert by_type["document_declared"]["branch_ids"] is None
    assert copied["ordering"] == saved["ordering"]
    custom = [
        {field: value for field, value in rule.items() if field != "platform"}
        for rule in copied["rules"]
        if not rule["platform"]
    ]
    updated = ok(
        await client.put(
            endpoint,
            json={"rules": custom, "ordering": copied["ordering"]},
            headers={"If-Match": response.headers["etag"]},
        )
    )
    assert updated["rules"] == copied["rules"]
    unchanged = ok(await client.get(f"{source}/rules"))
    assert unchanged["rules"] == saved["rules"]
