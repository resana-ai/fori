"""Fori's versioned legal configuration (spec §3 "platform rules", §10, §13 q2/q9).

Minimum working age, the young-worker band, the night-work window and the year's minimum wage are
reference data owned by Fori until Core publishes labour-law data; ops change them only with a
lawyer's approval (``/v1/ops/legal-config``, two-person rule). Values here are the defaults.
"""

from dataclasses import dataclass, field
from datetime import time
from typing import Literal

type PayPeriod = Literal["hourly", "daily", "monthly"]
type AgeBand = Literal["under_15", "young_worker", "adult"]

AGE_BANDS: tuple[AgeBand, ...] = ("under_15", "young_worker", "adult")


@dataclass(frozen=True, slots=True)
class LegalConfig:
    version: str
    jalali_year: int
    min_working_age: int = 15
    adult_age: int = 18
    night_start: time = time(22, 0)
    night_end: time = time(6, 0)
    weekly_hours: int = 44
    # minimum wage in rials per period (illustrative reference values; ops keep them current)
    min_wage: dict[PayPeriod, int] = field(default_factory=dict)

    def min_wage_for(self, period: PayPeriod) -> int:
        return self.min_wage[period]


DEFAULT_LEGAL = LegalConfig(
    version="legal-1405.1",
    jalali_year=1405,
    min_wage={"monthly": 125_000_000, "daily": 4_166_667, "hourly": 710_227},
)


def legal_config() -> LegalConfig:
    """The configuration in force (ops overrides are loaded into the settings store)."""
    return DEFAULT_LEGAL
