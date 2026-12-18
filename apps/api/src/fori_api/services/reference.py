"""Ops-owned reference data (two-person rule): lint dictionary additions, the legal
configuration (minimum age, night hours, the year's minimum wage) and holiday calendars.
"""

from datetime import time
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from fori_api.domain.legal import DEFAULT_LEGAL, LegalConfig
from fori_api.domain.lint import Term, extra_terms
from fori_api.domain.shifts import parse_time
from fori_api.models.org import ReferenceConfig


async def lint_extras(session: AsyncSession) -> tuple[Term, ...]:
    row = await session.get(ReferenceConfig, "lint_dictionary")
    return extra_terms(row.value.get("terms", [])) if row else ()


def legal_from(value: dict[str, Any], version: str) -> LegalConfig:
    def clock(key: str, default: time) -> time:
        return parse_time(value[key]) if value.get(key) else default

    return LegalConfig(
        version=version,
        jalali_year=int(value.get("jalali_year", DEFAULT_LEGAL.jalali_year)),
        min_working_age=int(value.get("min_working_age", DEFAULT_LEGAL.min_working_age)),
        adult_age=int(value.get("adult_age", DEFAULT_LEGAL.adult_age)),
        night_start=clock("night_start", DEFAULT_LEGAL.night_start),
        night_end=clock("night_end", DEFAULT_LEGAL.night_end),
        weekly_hours=int(value.get("weekly_hours", DEFAULT_LEGAL.weekly_hours)),
        min_wage={**DEFAULT_LEGAL.min_wage, **value.get("min_wage", {})},
    )


async def legal(session: AsyncSession) -> LegalConfig:
    row = await session.get(ReferenceConfig, "legal")
    return legal_from(row.value, row.version) if row else DEFAULT_LEGAL
