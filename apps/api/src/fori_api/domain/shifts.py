"""Shift times on the Iranian week (Saturday = 0 … Friday = 6) and night-work detection.

A shift may cross midnight (``end <= start``). It "includes night hours" when it overlaps the legal
night window (22:00–06:00) by at least one minute; that flag cannot be switched off by hand
(spec §3 "shift template").
"""

from dataclasses import dataclass
from datetime import datetime, time, timedelta

from fori_api.domain.legal import LegalConfig, legal_config
from fori_common.persian import to_persian_digits

WEEKDAYS_FA = ("شنبه", "یکشنبه", "دوشنبه", "سه‌شنبه", "چهارشنبه", "پنجشنبه", "جمعه")
DAY = 24 * 60


def minutes(value: time) -> int:
    return value.hour * 60 + value.minute


def span(start: time, end: time) -> tuple[int, int]:
    """Minutes from midnight of the start day; the end is moved to the next day if needed."""
    s, e = minutes(start), minutes(end)
    return (s, e + DAY) if e <= s else (s, e)


def duration_minutes(start: time, end: time) -> int:
    s, e = span(start, end)
    return e - s


def fits_hours(local: datetime, duration_min: int, start: time, end: time) -> bool:
    opened = datetime.combine(local.date(), start, local.tzinfo)
    closed = opened + timedelta(minutes=duration_minutes(start, end))
    return opened <= local and local + timedelta(minutes=duration_min) <= closed


def overlaps_night(start: time, end: time, config: LegalConfig | None = None) -> bool:
    cfg = config or legal_config()
    s, e = span(start, end)
    ns, ne = span(cfg.night_start, cfg.night_end)
    # the night window that ends this morning, the one that starts tonight, and tomorrow's
    windows = [(ns - DAY, ne - DAY), (ns, ne), (ns + DAY, ne + DAY)]
    return any(min(e, we) - max(s, ws) > 0 for ws, we in windows)


def weekday_iran(python_weekday: int) -> int:
    """Python's Monday=0 → Iranian Saturday=0."""
    return (python_weekday + 2) % 7


@dataclass(frozen=True, slots=True)
class Shift:
    key: str
    name: str
    start: time
    end: time
    weekdays: tuple[int, ...] = (0, 1, 2, 3, 4, 5)

    @property
    def includes_night_hours(self) -> bool:
        return overlaps_night(self.start, self.end)

    @property
    def young_worker_allowed(self) -> bool:
        return not self.includes_night_hours

    def label(self) -> str:
        """``"صبح ۰۷:۰۰ تا ۱۵:۰۰"``: shown to applicants, so in Persian digits."""
        return to_persian_digits(f"{self.name} {self.start:%H:%M} تا {self.end:%H:%M}")


def parse_time(value: str) -> time:
    """``"7:00"``, ``"07:00"`` or ``"۰۷:۰۰"`` → ``time``; raises ``ValueError``."""
    from fori_common.persian import to_latin_digits

    hh, _, mm = to_latin_digits(value.strip()).partition(":")
    hour, minute = int(hh), int(mm or 0)
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError(value)
    return time(hour, minute)
