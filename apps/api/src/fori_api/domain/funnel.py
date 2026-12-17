"""Funnel stages and rates for branches, regions, requisitions and channels (counts only)."""

from dataclasses import dataclass
from statistics import median

STAGES = (
    "views",
    "apply_started",
    "applied",
    "eligible",
    "booked",
    "attended",
    "offered",
    "accepted",
    "started",
)


def _rate(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 4) if denominator else None


@dataclass(frozen=True, slots=True)
class Funnel:
    stages: dict[str, int]

    @property
    def rates(self) -> dict[str, float | None]:
        s = self.stages
        return {
            "completion": _rate(s["applied"], s["apply_started"]),
            "booking": _rate(s["booked"], s["eligible"]),
            "attendance": _rate(s["attended"], s["booked"]),
            "offer_acceptance": _rate(s["accepted"], s["offered"]),
            "day_one": _rate(s["started"], s["accepted"]),
        }


def median_days(durations_seconds: list[float]) -> float | None:
    return round(median(durations_seconds) / 86400, 1) if durations_seconds else None
