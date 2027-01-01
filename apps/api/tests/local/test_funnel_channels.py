from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient

from fori_api.models import FunnelEvent

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

AT = datetime(2026, 3, 30, 10, tzinfo=UTC)


async def test_abandoned_channels_count_only_in_scope(client: AsyncClient, shop: Any) -> None:
    async with shop.session() as session:
        for source, kind, branch, req, at in (
            ("qr", "view", "here", shop.requisition, AT),
            ("qr", "apply_start", "here", shop.requisition, AT),
            ("link", "view", "here", shop.requisition, AT),
            ("resana", "view", "here", shop.requisition, AT - timedelta(days=1)),
            ("board", "view", "near", shop.requisition, AT),
            ("own_channel", "view", "here", "other-requisition", AT),
            ("bot", "step", "here", shop.requisition, AT),
        ):
            session.add(
                FunnelEvent(
                    tenant_id=shop.org,
                    requisition_id=req,
                    branch_id=shop.branches[branch],
                    channel=source,
                    kind=kind,
                    at=at,
                )
            )

    response = await client.get(
        "/v1/reports/funnel",
        params={
            "branch_id": shop.branches["here"],
            "requisition_id": shop.requisition,
            "from": "2026-03-30",
            "to": "2026-03-30",
            "group_by": "day",
        },
    )
    assert response.status_code == 200, response.text
    report = response.json()
    channels = {row["channel"]: row["stages"] for row in report["by_channel"]}
    assert set(channels) == {"link", "qr"}
    assert channels["qr"]["views"] == channels["qr"]["apply_started"] == 1
    assert channels["link"]["views"] == 1
    assert channels["link"]["apply_started"] == 0
    assert report["stages"]["applied"] == 0
    assert report["series"] == [{"from": "2026-03-30", "stages": report["stages"]}]
    for stage, total in report["stages"].items():
        assert sum(row[stage] for row in channels.values()) == total


async def test_tracked_board_and_direct_application(client: AsyncClient, shop: Any) -> None:
    await shop.person("Mina", source_channel="board")
    await shop.person("Parsa", source_channel="walk_in")
    async with shop.session() as session:
        for channel, kind in (("api", "view"), ("board", "view"), ("api", "apply_start")):
            session.add(
                FunnelEvent(
                    tenant_id=shop.org,
                    requisition_id=shop.requisition,
                    branch_id=shop.branches["here"],
                    channel=channel,
                    kind=kind,
                )
            )

    response = await client.get("/v1/reports/funnel", params={"group_by": "channel"})
    assert response.status_code == 200, response.text
    report = response.json()
    channels = {row["channel"]: row["stages"] for row in report["by_channel"]}
    assert set(channels) == {"board", "walk_in"}
    assert channels["board"]["views"] == 2
    assert channels["board"]["apply_started"] == channels["board"]["applied"] == 1
    assert channels["walk_in"]["views"] == 0
    assert channels["walk_in"]["applied"] == 1
    for stage, total in report["stages"].items():
        assert sum(row[stage] for row in channels.values()) == total
