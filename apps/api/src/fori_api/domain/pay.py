"""Transparent pay: mandatory on every requisition and checked against the legal minimum wage."""

from dataclasses import dataclass
from typing import Literal

from fori_api.domain.display import toman
from fori_api.domain.legal import LegalConfig, PayPeriod, legal_config

PERIOD_FA: dict[str, str] = {"hourly": "ساعتی", "daily": "روزانه", "monthly": "ماهانه"}


@dataclass(frozen=True, slots=True)
class Pay:
    min: int  # Rials
    max: int | None
    period: PayPeriod
    insurance: bool
    basis: str | None = None  # declared calculation basis when below the minimum (e.g. part-time)

    def display(self) -> str:
        amount = (
            toman(self.min)
            if not self.max or self.max == self.min
            else (f"{toman(self.min).removesuffix(' تومان')} تا {toman(self.max)}")
        )
        insurance = "با بیمه" if self.insurance else "بدون بیمه"
        return f"{amount} {PERIOD_FA[self.period]}، {insurance}"


type PayIssue = Literal["below_minimum", "range_inverted"]


def pay_issues(pay: Pay, config: LegalConfig | None = None) -> list[PayIssue]:
    cfg = config or legal_config()
    issues: list[PayIssue] = []
    if pay.max is not None and pay.max < pay.min:
        issues.append("range_inverted")
    if pay.min < cfg.min_wage_for(pay.period) and not (pay.basis and pay.basis.strip()):
        issues.append("below_minimum")
    return issues
