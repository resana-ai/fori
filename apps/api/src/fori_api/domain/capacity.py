"""Slot capacity, overbooking and slot generation from capacity templates (spec §2 s5, §3).

Overbooking is slot-level only: effective = capacity × min(1 ÷ 30-day attendance rate of the same
branch, HQ cap — default 1.25); factor 1 until the branch has 30 bookings in the window. No
individual no-show prediction exists anywhere.
"""

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Literal

from fori_api.domain.display import TEHRAN
from fori_api.domain.shifts import overlaps_night, weekday_iran

type SlotKind = Literal["group_interview", "trial_shift"]

MAX_SLOTS_PER_DAY = 20
MIN_HORIZON, MAX_HORIZON = 7, 28
MIN_BOOKINGS_FOR_FACTOR = 30


def overbook_factor(attendance_rate: float | None, bookings_30d: int, cap: float) -> float:
    if cap <= 1 or attendance_rate is None or bookings_30d < MIN_BOOKINGS_FOR_FACTOR:
        return 1.0
    if attendance_rate <= 0:
        return cap
    return max(1.0, min(1 / attendance_rate, cap))


def effective_capacity(capacity: int, factor: float) -> int:
    """Seats that may be booked; never fewer than the real capacity."""
    return max(capacity, math.floor(capacity * factor + 1e-9))


@dataclass(frozen=True, slots=True)
class CapacityTemplate:
    id: str
    branch_id: str
    kind: SlotKind
    weekdays: tuple[int, ...]  # Saturday = 0
    start: time
    duration_min: int
    capacity: int
    host_user_ids: tuple[str, ...] = ()
    trial_pay: int | None = None  # Rials, required for trial shifts


@dataclass(frozen=True, slots=True)
class PlannedSlot:
    branch_id: str
    template_id: str
    kind: SlotKind
    starts_at: datetime  # UTC
    duration_min: int
    capacity: int
    effective_capacity: int
    host_user_ids: tuple[str, ...]
    trial_pay: int | None
    includes_night: bool


def plan_slots(
    templates: Sequence[CapacityTemplate],
    *,
    today: date,
    horizon_days: int,
    holidays: Iterable[date],
    closures: Iterable[date],
    existing: Iterable[tuple[str, datetime]],
    factors: dict[str, float] | None = None,
    interviews_on_holidays: bool = False,
) -> list[PlannedSlot]:
    """Slots missing in ``[today, today + horizon)``; existing ``(branch_id, starts_at)`` are kept.

    Holidays (unless the branch opts in) and branch closures are skipped; at most 20 slots per
    branch per day.
    """
    horizon = min(max(horizon_days, MIN_HORIZON), MAX_HORIZON)
    off = set(closures) | (set() if interviews_on_holidays else set(holidays))
    have = {(b, s.astimezone(TEHRAN).replace(tzinfo=None)) for b, s in existing}
    per_day: dict[tuple[str, date], int] = {}
    for branch_id, local_start in have:
        per_day[(branch_id, local_start.date())] = (
            per_day.get((branch_id, local_start.date()), 0) + 1
        )
    planned: list[PlannedSlot] = []
    for offset in range(horizon):
        day = today + timedelta(days=offset)
        if day in off:
            continue
        for tpl in sorted(templates, key=lambda t: (t.branch_id, t.start, t.id)):
            if weekday_iran(day.weekday()) not in tpl.weekdays:
                continue
            local_start = datetime.combine(day, tpl.start)
            if (tpl.branch_id, local_start) in have:
                continue
            count = per_day.get((tpl.branch_id, day), 0)
            if count >= MAX_SLOTS_PER_DAY:
                continue
            per_day[(tpl.branch_id, day)] = count + 1
            factor = (factors or {}).get(tpl.branch_id, 1.0)
            end = (local_start + timedelta(minutes=tpl.duration_min)).time()
            planned.append(
                PlannedSlot(
                    branch_id=tpl.branch_id,
                    template_id=tpl.id,
                    kind=tpl.kind,
                    starts_at=local_start.replace(tzinfo=TEHRAN).astimezone(UTC),
                    duration_min=tpl.duration_min,
                    capacity=tpl.capacity,
                    effective_capacity=effective_capacity(tpl.capacity, factor),
                    host_user_ids=tpl.host_user_ids,
                    trial_pay=tpl.trial_pay,
                    includes_night=overlaps_night(tpl.start, end),
                )
            )
    return planned
