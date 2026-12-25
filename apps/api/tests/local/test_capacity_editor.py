"""The capacity editor and its card have exactly the same rights as the branch."""

from typing import Any

import pytest
from httpx import AsyncClient

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


async def test_capacity_editor_respects_assignment_scope_and_revision(
    client: AsyncClient, shop: Any, act: Any
) -> None:
    path = f"/v1/branches/{shop.branches['here']}/capacity-templates"
    template = {
        "kind": "group_interview",
        "weekdays": [0, 2],
        "start": "11:30",
        "duration_min": 45,
        "capacity": 4,
    }
    rows = {"items": [template]}
    act("manager", scopes=frozenset({"fori.branches:read"}))
    view = await client.get(path)
    assert view.status_code == 200
    assert view.json()["editable"] is False
    tag = {"If-Match": view.headers["etag"]}
    assert (await client.put(path, json=rows, headers=tag)).status_code == 403
    act("manager_b")
    assert (await client.get(path)).status_code == 403
    assert (await client.put(path, json=rows, headers=tag)).status_code == 403
    act("manager")
    assert (await client.get(path)).json()["editable"] is True
    saved = await client.put(path, json=rows, headers=tag)
    assert saved.status_code == 200, saved.text
    assert saved.json()["editable"] is True
    assert saved.headers["etag"] != tag["If-Match"]
    assert (await client.put(path, json={"items": []}, headers=tag)).status_code == 412
    again = (await client.get(path)).json()
    assert len(again["items"]) == 1
    assert {k: again["items"][0][k] for k in template} == template

    # A trial shift and an interview cannot occupy the same start. The whole
    # operation must be rejected, with the original plan and version unchanged.
    collision = {**template, "kind": "trial_shift", "weekdays": [2, 3], "trial_pay": 50000}
    proposed = {"items": [template, collision]}
    fresh = {"If-Match": saved.headers["etag"]}
    assert (await client.put(path, json=proposed, headers=fresh)).status_code == 422
    reread = await client.get(path)
    assert reread.headers["etag"] == fresh["If-Match"]
    assert reread.json() == again
    collision["active"] = False
    assert (await client.put(path, json=proposed, headers=fresh)).status_code == 200
