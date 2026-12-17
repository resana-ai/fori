"""Aggregate fairness monitoring: the four-fifths rule on voluntary self-identification.

Only aggregate counts per group; groups smaller than 30 people are hidden (spec §3, §10). The
self-identification is never visible to branch managers and never feeds a rule.
"""

from dataclasses import dataclass

MIN_GROUP = 30
FOUR_FIFTHS = 0.8


@dataclass(frozen=True, slots=True)
class GroupRate:
    group: str
    selected: int
    total: int

    @property
    def rate(self) -> float:
        return self.selected / self.total if self.total else 0.0


@dataclass(frozen=True, slots=True)
class FairnessReport:
    groups: tuple[GroupRate, ...]
    hidden_groups: int
    impact_ratio: float | None
    flagged: bool


def four_fifths(
    counts: dict[str, tuple[int, int]], *, min_group: int = MIN_GROUP
) -> FairnessReport:
    """``counts`` = group → (selected, total); ratio = lowest ÷ highest rate of shown groups."""
    shown = [GroupRate(g, s, t) for g, (s, t) in sorted(counts.items()) if t >= min_group]
    hidden = sum(1 for _, t in counts.values() if t < min_group)
    rates = [g.rate for g in shown]
    if len(shown) < 2 or max(rates) == 0:
        return FairnessReport(tuple(shown), hidden, None, False)
    ratio = min(rates) / max(rates)
    return FairnessReport(tuple(shown), hidden, round(ratio, 3), ratio < FOUR_FIFTHS)
