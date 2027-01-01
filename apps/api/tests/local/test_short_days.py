from datetime import datetime, time, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from fori_api import clock
from fori_api.domain.display import TEHRAN
from fori_api.domain.shifts import weekday_iran
from fori_api.ids import new_id
from fori_api.models import Branch, CapacityTemplate, Slot
from fori_api.services import scheduling

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


@pytest.mark.parametrize("source", ["manual", "template"])
@pytest.mark.parametrize(
    ("start", "end", "allowed"),
    [
        ("09:00", "17:00", {time(9), time(16)}),
        ("21:00", "02:00", {time(22), time(23, 30), time(23, 45)}),
    ],
)
async def test_short_hours_contain_the_whole_slot(
    client: AsyncClient,
    shop: Any,
    act: Any,
    key: Any,
    core: Any,
    source: str,
    start: str,
    end: str,
    allowed: set[time],
) -> None:
    act("admin")
    day = clock.now().astimezone(TEHRAN).date() + timedelta(days=14)
    branch_id = shop.branches["here"]
    durations = {
        time(9): 60,
        time(16): 60,
        time(16, 1): 60,
        time(22): 60,
        time(23, 30): 60,
        time(23, 45): 135,
        time(23, 46): 135,
    }
    async with shop.session() as session:
        branch = await session.get(Branch, branch_id)
        assert branch is not None
        branch.interviews_on_holidays = True
        for at, duration in durations.items():
            if source == "manual":
                session.add(
                    Slot(
                        id=new_id("slt"),
                        tenant_id=shop.org,
                        branch_id=branch_id,
                        kind="group_interview",
                        starts_at=datetime.combine(day, at, TEHRAN),
                        duration_min=duration,
                        capacity=1,
                        effective_capacity=1,
                    )
                )
            else:
                session.add(
                    CapacityTemplate(
                        id=new_id("cap"),
                        tenant_id=shop.org,
                        branch_id=branch_id,
                        kind="group_interview",
                        weekdays=[weekday_iran(day.weekday())],
                        start=at,
                        duration_min=duration,
                        capacity=1,
                    )
                )

    response = await client.post(
        f"/v1/branches/{branch_id}/closures",
        json={"day": day.isoformat(), "kind": "reduced_hours", "start": start, "end": end},
        headers=key(),
    )
    assert response.status_code == 201, response.text
    async with shop.session() as session:
        if source == "manual":
            rows = (await session.scalars(select(Slot).where(Slot.branch_id == branch_id))).all()
            assert {row.starts_at.astimezone(TEHRAN).time(): row.status for row in rows} == {
                at: "open" if at in allowed else "cancelled" for at in durations
            }
            assert response.json()["slots_cancelled"] == len(durations) - len(allowed)
        else:
            planned = await scheduling.generate(
                session,
                core,
                tenant_id=shop.org,
                branch_ids=[branch_id],
                today=day,
                horizon_days=7,
                dry_run=True,
            )
            assert {row.starts_at.astimezone(TEHRAN) for row in planned} == {
                datetime.combine(day, at, TEHRAN) for at in allowed
            }
            assert response.json()["slots_cancelled"] == 0
