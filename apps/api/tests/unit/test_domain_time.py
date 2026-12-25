"""Shifts, holidays, quiet hours, capacity and slot generation."""

from datetime import UTC, date, datetime, time, timedelta

import pytest

from fori_api.domain.calendar import (
    calendar_version,
    gregorian_to_islamic_year,
    holiday_dates,
    holidays,
    islamic_to_gregorian,
)
from fori_api.domain.capacity import (
    MAX_SLOTS_PER_DAY,
    CapacityTemplate,
    effective_capacity,
    overbook_factor,
    plan_slots,
)
from fori_api.domain.display import TEHRAN, clock, day_month, full_date, slot_display, toman
from fori_api.domain.quiet_hours import in_quiet_hours, schedule
from fori_api.domain.shifts import Shift, duration_minutes, overlaps_night, parse_time, weekday_iran


@pytest.mark.parametrize(
    ("start", "end", "night"),
    [
        (time(7), time(15), False),
        (time(15), time(23), True),  # one hour after 22:00
        (time(15), time(22), False),
        (time(6), time(14), False),
        (time(5), time(13), True),  # starts before 06:00
        (time(22), time(6), True),
        (time(20), time(2), True),  # crosses midnight
        (time(0), time(0), True),  # 24 h
    ],
)
def test_night_hours(start: time, end: time, night: bool) -> None:
    assert overlaps_night(start, end) is night
    assert Shift("x", "x", start, end).young_worker_allowed is (not night)


def test_shift_helpers() -> None:
    assert duration_minutes(time(22), time(6)) == 480
    assert parse_time("۰۷:۳۰") == time(7, 30)
    with pytest.raises(ValueError, match="25"):
        parse_time("25:00")
    assert weekday_iran(date(2027, 2, 20).weekday()) == 0  # a Saturday
    assert Shift("m", "صبح", time(7), time(15)).label() == "صبح ۰۷:۰۰ تا ۱۵:۰۰"


def test_holidays_of_1405() -> None:
    days = holidays(1405)
    names = {h.name for h in days}
    assert {"نوروز", "عاشورای حسینی", "عید فطر", "پیروزی انقلاب اسلامی"} <= names
    assert days[0].day == date(2026, 3, 21)
    assert all(date(2026, 3, 21) <= h.day <= date(2027, 3, 20) for h in days)
    assert calendar_version(1405) == "1405.p1"
    assert date(2027, 2, 11) in holiday_dates(date(2027, 2, 1), date(2027, 2, 28))
    assert islamic_to_gregorian(1448, 1, 10) == date(2026, 6, 25)
    assert gregorian_to_islamic_year(date(2026, 6, 25)) == 1448


def test_display_strings() -> None:
    assert toman(7_900_000) == "۷۹۰٬۰۰۰ تومان"
    assert day_month(date(2027, 4, 4)) == "۱۵ فروردین"
    assert full_date(date(2027, 2, 28)) == "یکشنبه ۹ اسفند"
    assert full_date(date(2027, 2, 28), with_year=True) == "یکشنبه ۹ اسفند ۱۴۰۵"
    assert clock(time(9, 5)) == "۰۹:۰۵"
    assert slot_display(datetime(2027, 2, 28, 6, 30, tzinfo=UTC)) == "یکشنبه ۹ اسفند، ساعت ۱۰:۰۰"


def tehran(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=TEHRAN)


def test_quiet_hours_move_early_morning_reminders_to_the_evening_before() -> None:
    day = date(2027, 2, 28)
    assert in_quiet_hours(tehran(day, 23))
    assert in_quiet_hours(tehran(day, 7, 59))
    assert not in_quiet_hours(tehran(day, 8))
    assert not in_quiet_hours(tehran(day, 21, 59))
    slot = tehran(day, 7, 30)
    now = tehran(day - timedelta(days=2), 12)
    confirm = schedule(slot - timedelta(hours=24), deadline=slot, now=now)
    assert confirm == tehran(day - timedelta(days=1), 8)  # 08:00 the day before is nearer
    reminder = schedule(slot - timedelta(hours=2), deadline=slot, now=now)
    assert reminder == tehran(day - timedelta(days=1), 21, 59)  # the evening before
    normal = schedule(tehran(day, 10), deadline=tehran(day, 12), now=now)
    assert normal == tehran(day, 10)
    assert schedule(tehran(day, 12), deadline=tehran(day, 12), now=now) is None


def test_quiet_hours_forward_or_drop() -> None:
    day = date(2027, 2, 28)
    late = tehran(day, 23, 30)  # wanted at 23:30, the evening before is already past
    slot = tehran(day + timedelta(days=1), 11)
    when = schedule(late, deadline=slot, now=tehran(day, 22, 30))
    assert when == tehran(day + timedelta(days=1), 8)
    assert (
        schedule(late, deadline=tehran(day + timedelta(days=1), 8, 10), now=tehran(day, 22, 30))
        is None
    )


def test_overbooking_factor() -> None:
    assert overbook_factor(0.5, 10, 1.25) == 1.0  # fewer than 30 bookings
    assert overbook_factor(0.5, 40, 1.25) == 1.25  # capped
    assert overbook_factor(0.9, 40, 1.25) == pytest.approx(1 / 0.9)
    assert overbook_factor(0.9, 40, 1) == 1.0  # switched off
    assert overbook_factor(0.0, 40, 1.25) == 1.25
    assert overbook_factor(None, 40, 1.25) == 1.0
    assert effective_capacity(8, 1.25) == 10
    assert effective_capacity(8, 1.0) == 8


def test_slot_generation_skips_holidays_closures_and_existing() -> None:
    saturday = date(2027, 2, 20)
    tpl = CapacityTemplate(
        "cap_1", "br_a", "group_interview", (0, 1), time(10), 30, 8, ("usr_ali",)
    )
    existing = [("br_a", tehran(saturday, 10).astimezone(UTC))]
    planned = plan_slots(
        [tpl],
        today=saturday,
        horizon_days=7,
        holidays={saturday + timedelta(days=7)},
        closures={saturday + timedelta(days=1)},
        existing=existing,
        factors={"br_a": 1.25},
    )
    assert planned == []  # Saturday exists, Sunday closed, next Saturday is beyond the horizon
    planned = plan_slots(
        [tpl], today=saturday, horizon_days=14, holidays=set(), closures=set(), existing=existing
    )
    days = sorted(s.starts_at.astimezone(TEHRAN).date() for s in planned)
    assert days == [
        saturday + timedelta(days=1),
        saturday + timedelta(days=7),
        saturday + timedelta(days=8),
    ]
    assert planned[0].starts_at.tzinfo == UTC
    assert planned[0].effective_capacity == 8
    assert not planned[0].includes_night
    on_holiday = plan_slots(
        [tpl],
        today=saturday,
        horizon_days=7,
        holidays={saturday},
        closures=set(),
        existing=[],
        interviews_on_holidays=True,
    )
    assert on_holiday[0].starts_at.astimezone(TEHRAN).date() == saturday


def test_at_most_twenty_slots_a_day() -> None:
    saturday = date(2027, 2, 20)
    templates = [
        CapacityTemplate(
            f"cap_{i}", "br_a", "group_interview", (0,), time(8 + i // 4, (i % 4) * 15), 15, 5
        )
        for i in range(25)
    ]
    planned = plan_slots(
        templates, today=saturday, horizon_days=1, holidays=set(), closures=set(), existing=[]
    )
    assert len(planned) == MAX_SLOTS_PER_DAY
