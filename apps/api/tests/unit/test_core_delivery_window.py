"""Real Core must see the same quiet-hour phase as Fori's frozen business time."""

import sys
from datetime import UTC, datetime, time, timedelta

import pytest

from fori_api.domain.display import TEHRAN
from fori_api.domain.quiet_hours import in_quiet_hours


@pytest.mark.parametrize(
    ("hour", "minute"), [(7, 59), (8, 0), (10, 0), (21, 59), (22, 0), (23, 57)]
)
def test_core_delivery_window_preserves_a_full_day(
    frozen_clock: datetime, hour: int, minute: int
) -> None:
    # Cover runs that start either side of both boundaries, including a year rollover.
    now = datetime(2026, 12, 31, hour, minute, 23, tzinfo=TEHRAN).astimezone(UTC)
    realcore = sys.modules["fori_realcore"]
    window = realcore.delivery_window(now, frozen_clock)
    start, end = map(time.fromisoformat, window.split("-"))
    count = 0
    for index in range(24 * 60):
        elapsed = timedelta(minutes=index)
        actual = in_quiet_hours(now + elapsed, (start, end))
        assert actual == in_quiet_hours(frozen_clock + elapsed)
        count += int(actual)
    assert count == 10 * 60
