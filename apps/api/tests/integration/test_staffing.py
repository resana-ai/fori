"""The staffing board: seats, filled seats and the pipeline per branch and open requisition, the
rule behind each cell's risk, and the branches each role may see. Counts only."""

import json
from collections.abc import Callable
from typing import Any

import pytest
from httpx import AsyncClient

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


def cell(board: dict[str, Any], branch_id: str) -> dict[str, Any]:
    return next(c for c in board["cells"] if c["branch_id"] == branch_id)


async def test_the_board_counts_seats_and_the_pipeline_behind_them(
    client: AsyncClient, as_user: Callable[..., Any], world: dict[str, Any], h: Any
) -> None:
    a, b = world["a"], world["b"]
    board = await h.ok(await client.get("/v1/staffing"))
    assert board["slot_days"] == 7
    [requisition] = board["requisitions"]
    assert requisition["id"] == world["requisition_id"]
    assert requisition["title"] == "صندوقدار"
    assert (requisition["headcount"], requisition["filled"], requisition["gap"]) == (3, 0, 3)
    # the branch that misses more seats comes first
    assert [branch["id"] for branch in board["branches"]] == [b, a]
    assert [branch["gap"] for branch in board["branches"]] == [2, 1]
    assert all(branch["free_seats"] > 0 for branch in board["branches"])
    assert cell(board, a) == {
        "branch_id": a,
        "requisition_id": world["requisition_id"],
        "opening_id": world["openings"][a],
        "status": "open",
        "headcount": 1,
        "filled": 0,
        "gap": 1,
        "in_progress": 0,
        "waiting": 0,
        "interviewing": 0,
        "offered": 0,
        "risk": "empty",
    }
    assert board["totals"] == {
        "headcount": 3,
        "filled": 0,
        "gap": 3,
        "in_progress": 0,
        "branches_short": 2,
        "empty": 2,
        "thin": 0,
    }

    # one person for each branch: enough for the single seat of A, one short of B's two
    await h.apply_to(client, world, phone="09126661001")
    await h.apply_to(client, world, phone="09126661002", branches=[b, a])
    as_user("usr_admin")
    board = await h.ok(await client.get("/v1/staffing"))
    assert (cell(board, a)["in_progress"], cell(board, a)["risk"]) == (1, "on_track")
    assert (cell(board, b)["in_progress"], cell(board, b)["risk"]) == (1, "thin")
    assert cell(board, a)["waiting"] == 1
    assert board["totals"]["in_progress"] == 2
    assert (board["totals"]["empty"], board["totals"]["thin"]) == (0, 1)

    # an interview moves a person along; someone who does not meet the rules is not in the pipeline
    await h.interviewed(client, as_user, world, "09126661003", name="سارا احمدی")
    await h.apply_to(client, world, phone="09126661004", coverage=1)
    as_user("usr_admin")
    board = await h.ok(await client.get("/v1/staffing"))
    assert cell(board, a)["in_progress"] == 2
    assert cell(board, a)["interviewing"] == 1
    assert cell(board, a)["waiting"] == 1

    # counts only: nobody is named and no phone is on the board
    text = json.dumps(board, ensure_ascii=False)
    for secret in ("سارا احمدی", "مهدیس", "0912666", "+98912666"):
        assert secret not in text

    one = await h.ok(await client.get("/v1/staffing", params={"branch_id": a}))
    assert [branch["id"] for branch in one["branches"]] == [a]
    assert one["totals"]["headcount"] == 1
    region = await h.ok(await client.get("/v1/staffing", params={"region_id": world["region"]}))
    assert len(region["cells"]) == 2
    nothing = await h.ok(await client.get("/v1/staffing", params={"requisition_id": "req_none"}))
    assert (nothing["cells"], nothing["branches"], nothing["requisitions"]) == ([], [], [])
    assert nothing["totals"]["gap"] == 0


async def test_each_role_sees_the_board_of_its_own_branches(
    client: AsyncClient, as_user: Callable[..., Any], world: dict[str, Any], h: Any
) -> None:
    a, b = world["a"], world["b"]
    as_user("usr_manager")
    mine = await h.ok(await client.get("/v1/staffing"))
    assert [branch["id"] for branch in mine["branches"]] == [a]
    assert mine["totals"]["headcount"] == 1
    assert (await client.get("/v1/staffing", params={"branch_id": b})).status_code == 403
    as_user("usr_manager_b")
    assert [x["id"] for x in (await h.ok(await client.get("/v1/staffing")))["branches"]] == [b]
    as_user("usr_region")
    assert len((await h.ok(await client.get("/v1/staffing")))["branches"]) == 2
    as_user("usr_viewer")
    assert len((await h.ok(await client.get("/v1/staffing")))["branches"]) == 2
    as_user("usr_admin", scopes=frozenset({"fori.requisitions:read"}))
    assert (await client.get("/v1/staffing")).status_code == 403

    # a paused ad still counts as a seat to fill; a closed requisition leaves the board
    as_user("usr_admin")
    paused = await client.post(f"/v1/openings/{world['openings'][a]}/pause", headers=h.key())
    if paused.status_code == 200:
        board = await h.ok(await client.get("/v1/staffing"))
        assert cell(board, a)["status"] == "paused"
    short = await h.ok(await client.get("/v1/staffing", params={"only_short": "true"}))
    assert {c["branch_id"] for c in short["cells"]} == {a, b}
