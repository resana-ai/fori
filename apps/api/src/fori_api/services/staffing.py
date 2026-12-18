"""The staffing board: for every branch and every open requisition, how many seats there are, how
many are filled and how many people are still in the pipeline for the rest.

Counts only, like every report of Fori: no applicant is named here. A cell's ``risk`` is a plain
rule over those counts, not a prediction: ``covered`` when nothing is missing, ``empty`` when seats
are missing and nobody is in the pipeline, ``thin`` when fewer people are in the pipeline than
seats are missing, otherwise ``on_track``.
"""

from collections import defaultdict
from datetime import date, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from fori_api import clock
from fori_api.domain.display import TEHRAN
from fori_api.domain.statuses import FINAL_APPLICATION
from fori_api.models.candidates import Application
from fori_api.models.hiring import Opening, Requisition
from fori_api.models.org import Branch
from fori_api.models.scheduling import Slot

# a branch that filled its seats stays on the board as covered while the requisition is still open
ON_BOARD = ("open", "paused", "filled")
# out of the pipeline: decided either way, or told they do not meet the rules
OUT = (*sorted(FINAL_APPLICATION), "not_eligible")
SLOT_DAYS = 7


def days_left(deadline: date | None, today: date) -> int | None:
    return (deadline - today).days if deadline else None


def risk_of(gap: int, in_progress: int) -> str:
    if gap <= 0:
        return "covered"
    if in_progress == 0:
        return "empty"
    return "thin" if in_progress < gap else "on_track"


async def board(
    session: AsyncSession,
    *,
    branch_ids: frozenset[str] | None,
    requisition_id: str | None = None,
    only_short: bool = False,
) -> dict[str, Any]:
    now = clock.now()
    stmt = (
        select(Opening, Requisition, Branch)
        .join(Requisition, Requisition.id == Opening.requisition_id)
        .join(Branch, Branch.id == Opening.branch_id)
        .where(
            Opening.status.in_(ON_BOARD),
            Requisition.status == "open",
            Branch.status == "active",
        )
    )
    if branch_ids is not None:
        stmt = stmt.where(Opening.branch_id.in_(list(branch_ids) or [""]))
    if requisition_id:
        stmt = stmt.where(Opening.requisition_id == requisition_id)
    rows = (await session.execute(stmt)).all()
    requisition_ids = sorted({requisition.id for _, requisition, _ in rows})
    branch_keys = sorted({branch.id for _, _, branch in rows})

    first_choice = Application.branch_prefs[0].astext
    pipeline: dict[tuple[str, str], dict[str, int]] = defaultdict(lambda: defaultdict(int))
    if rows:
        counted = await session.execute(
            select(Application.requisition_id, first_choice, Application.status, func.count())
            .where(
                Application.requisition_id.in_(requisition_ids),
                first_choice.in_(branch_keys),
                Application.status.not_in(OUT),
            )
            .group_by(Application.requisition_id, first_choice, Application.status)
        )
        for req_id, branch_id, status, count in counted.all():
            pipeline[(branch_id, req_id)][status] += int(count)
    free_seats: dict[str, int] = {}
    if branch_keys:
        seats = await session.execute(
            select(Slot.branch_id, func.sum(Slot.effective_capacity - Slot.booked_count))
            .where(
                Slot.branch_id.in_(branch_keys),
                Slot.status == "open",
                Slot.starts_at > now,
                Slot.starts_at < now + timedelta(days=SLOT_DAYS),
            )
            .group_by(Slot.branch_id)
        )
        free_seats = {branch_id: max(0, int(total or 0)) for branch_id, total in seats.all()}

    today = now.astimezone(TEHRAN).date()
    cells: list[dict[str, Any]] = []
    for opening, requisition, branch in rows:
        stages = pipeline[(branch.id, requisition.id)]
        in_progress = sum(stages.values())
        gap = max(0, opening.headcount - opening.filled_count)
        cells.append(
            {
                "branch_id": branch.id,
                "requisition_id": requisition.id,
                "opening_id": opening.id,
                "status": opening.status,
                "headcount": opening.headcount,
                "filled": opening.filled_count,
                "gap": gap,
                "in_progress": in_progress,
                "waiting": stages["submitted"]
                + stages["eligible"]
                + stages["needs_review"]
                + stages["waitlisted"],
                "interviewing": stages["booked"]
                + stages["interviewed"]
                + stages["trial"]
                + stages["on_hold"],
                "offered": stages["offered"],
                "risk": risk_of(gap, in_progress),
            }
        )
    if only_short:
        cells = [cell for cell in cells if cell["gap"] > 0]

    def total(items: list[dict[str, Any]], key: str) -> int:
        return sum(int(item[key]) for item in items)

    def summed(items: list[dict[str, Any]]) -> dict[str, int]:
        return {key: total(items, key) for key in ("headcount", "filled", "gap", "in_progress")}

    by_branch: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_requisition: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for cell in cells:
        by_branch[cell["branch_id"]].append(cell)
        by_requisition[cell["requisition_id"]].append(cell)
    branches = {branch.id: branch for _, _, branch in rows}
    requisitions = {requisition.id: requisition for _, requisition, _ in rows}
    return {
        "today": today,
        "slot_days": SLOT_DAYS,
        "requisitions": sorted(
            (
                {
                    "id": req_id,
                    "title": requisitions[req_id].title,
                    "employment_type": requisitions[req_id].employment_type,
                    "deadline": requisitions[req_id].deadline,
                    "days_left": days_left(requisitions[req_id].deadline, today),
                    **summed(items),
                }
                for req_id, items in by_requisition.items()
            ),
            key=lambda r: (-r["gap"], r["title"]),
        ),
        "branches": sorted(
            (
                {
                    "id": branch_id,
                    "name": branches[branch_id].name,
                    "code": branches[branch_id].code,
                    "city": branches[branch_id].city,
                    "region_id": branches[branch_id].region_id,
                    "free_seats": free_seats.get(branch_id, 0),
                    **summed(items),
                }
                for branch_id, items in by_branch.items()
            ),
            key=lambda b: (-b["gap"], b["name"]),
        ),
        "cells": cells,
        "totals": {
            **summed(cells),
            "branches_short": sum(1 for items in by_branch.values() if total(items, "gap") > 0),
            "empty": sum(1 for cell in cells if cell["risk"] == "empty"),
            "thin": sum(1 for cell in cells if cell["risk"] == "thin"),
        },
    }
