"""System role templates: linted, read-only starting points for a requisition (spec §3).

Each template carries default shifts, documents and rules; organisations copy one into their own
template or requisition and change it there. Every text here passes the lint with no finding.
"""

from dataclasses import dataclass, field
from typing import Any

from fori_api.domain.lint import DICTIONARY_VERSION


@dataclass(frozen=True, slots=True)
class SystemRole:
    key: str
    title: str
    shifts: tuple[dict[str, Any], ...]
    documents: tuple[str, ...] = ()
    rules: tuple[dict[str, Any], ...] = field(default_factory=tuple)


MORNING = {"key": "morning", "name": "صبح", "start": "07:00", "end": "15:00"}
EVENING = {"key": "evening", "name": "عصر", "start": "15:00", "end": "23:00"}
DAY = {"key": "day", "name": "روز", "start": "09:00", "end": "17:00"}
NIGHT = {"key": "night", "name": "شب", "start": "23:00", "end": "07:00"}
WEEK = [0, 1, 2, 3, 4, 5]
EVERY_DAY = [0, 1, 2, 3, 4, 5, 6]


def _shift(base: dict[str, Any], weekdays: list[int] = WEEK) -> dict[str, Any]:
    return {**base, "weekdays": weekdays}


SYSTEM_ROLES: tuple[SystemRole, ...] = (
    SystemRole(
        "cashier",
        "صندوقدار",
        (_shift(MORNING, EVERY_DAY), _shift(EVENING, EVERY_DAY)),
        ("national_id_card", "no_criminal_record"),
        ({"type": "shift_coverage", "params": {"min_per_week": 4}},),
    ),
    SystemRole(
        "sales",
        "فروشنده",
        (_shift(MORNING, EVERY_DAY), _shift(EVENING, EVERY_DAY)),
        ("national_id_card",),
        ({"type": "shift_coverage", "params": {"min_per_week": 4}},),
    ),
    SystemRole(
        "shelf_stocker",
        "قفسه‌چین",
        (_shift(MORNING), _shift(NIGHT)),
        ("national_id_card",),
        ({"type": "shift_coverage", "params": {"min_per_week": 3}},),
    ),
    SystemRole(
        "warehouse",
        "انباردار",
        (_shift(DAY), _shift(NIGHT)),
        ("national_id_card", "no_criminal_record"),
        ({"type": "shift_coverage", "params": {"min_per_week": 5}},),
    ),
    SystemRole(
        "courier",
        "پیک",
        (_shift(DAY, EVERY_DAY), _shift(EVENING, EVERY_DAY)),
        ("national_id_card", "no_criminal_record"),
        (
            {"type": "shift_coverage", "params": {"min_per_week": 4}},
            {
                "type": "custom_yes_no",
                "params": {"question": "گواهی‌نامه‌ی موتورسیکلت دارید؟", "required": "yes"},
            },
        ),
    ),
    SystemRole(
        "production",
        "کارگر خط تولید",
        (_shift(MORNING), _shift(EVENING), _shift(NIGHT)),
        ("national_id_card", "insurance_record"),
        ({"type": "shift_coverage", "params": {"min_per_week": 5}},),
    ),
    SystemRole(
        "call_center",
        "اپراتور مرکز تماس",
        (_shift(DAY), _shift(EVENING)),
        ("national_id_card", "education_certificate"),
        ({"type": "shift_coverage", "params": {"min_per_week": 4}},),
    ),
    SystemRole(
        "guard",
        "نگهبان",
        (_shift(DAY, EVERY_DAY), _shift(NIGHT, EVERY_DAY)),
        ("national_id_card", "no_criminal_record"),
        ({"type": "shift_coverage", "params": {"min_per_week": 5}},),
    ),
    SystemRole(
        "service",
        "نیروی خدماتی",
        (_shift(MORNING), _shift(EVENING)),
        ("national_id_card", "health_card"),
        ({"type": "shift_coverage", "params": {"min_per_week": 4}},),
    ),
    SystemRole(
        "cook",
        "آشپز",
        (_shift(DAY, EVERY_DAY), _shift(EVENING, EVERY_DAY)),
        ("national_id_card", "health_card"),
        (
            {"type": "document_declared", "params": {"doc_type": "health_card"}},
            {"type": "experience_declared", "params": {"min_band": "under_1y"}},
        ),
    ),
    SystemRole(
        "waiter",
        "گارسون",
        (_shift(DAY, EVERY_DAY), _shift(EVENING, EVERY_DAY)),
        ("national_id_card", "health_card"),
        (
            {"type": "shift_coverage", "params": {"min_per_week": 4}},
            {"type": "document_declared", "params": {"doc_type": "health_card"}},
        ),
    ),
)
BY_KEY = {role.key: role for role in SYSTEM_ROLES}


def as_template(role: SystemRole) -> dict[str, Any]:
    return {
        "id": role.key,
        "system": True,
        "title": role.title,
        "default_shifts": list(role.shifts),
        "default_documents": list(role.documents),
        "default_rules": list(role.rules),
        "lint_version": DICTIONARY_VERSION,
    }
