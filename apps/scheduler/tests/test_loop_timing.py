"""When a loop is due: intervals by the monotonic clock, daily loops once per Tehran day."""

from datetime import UTC, datetime, time

from fori_scheduler.loops import Loop, default_loops


async def _noop(*_: object) -> int:
    return 0


def test_interval_loops_wait_for_their_period() -> None:
    loop = Loop("holds", _noop, every=30)
    now = datetime(2026, 11, 1, 6, 30, tzinfo=UTC)
    assert loop.due(now, 0.0)
    loop.mark(now, 100.0)
    assert not loop.due(now, 129.9)
    assert loop.due(now, 130.0)


def test_daily_loops_run_once_a_day_after_their_tehran_time() -> None:
    loop = Loop("slots_daily", _noop, at=time(2, 0))
    before = datetime(2026, 10, 31, 22, 0, tzinfo=UTC)  # 01:30 in Tehran
    after = datetime(2026, 10, 31, 22, 45, tzinfo=UTC)  # 02:15 in Tehran
    assert not loop.due(before, 0.0)
    assert loop.due(after, 0.0)
    loop.mark(after, 0.0)
    assert not loop.due(datetime(2026, 11, 1, 10, 0, tzinfo=UTC), 99_999.0)
    assert loop.due(datetime(2026, 11, 1, 23, 0, tzinfo=UTC), 99_999.0)


def test_the_default_loops_cover_the_scheduler_rows_of_the_spec() -> None:
    names = [loop.name for loop in default_loops()]
    assert names == [
        "holds",
        "messages",
        "waitlist",
        "no_shows",
        "slots_daily",
        "slots",
        "capacity",
        "reconcile",
        "exports",
        "board_ads",
    ]
    assert len(set(names)) == len(names)
