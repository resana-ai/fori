"""Organisation structure: regions, branches, staff, shift and capacity templates, closures,
settings and user preferences (spec §3 "branches, regions and calendar", §5)."""

from datetime import date, datetime, time
from typing import Any

from sqlalchemy import (
    BigInteger,
    Computed,
    Float,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from fori_api.db import Base, TenantMixin, TimestampMixin, VersionMixin, utcnow
from fori_api.services.search import SEARCH_EXPRESSION


def jsonb_list() -> Any:
    return mapped_column(JSONB, default=list, server_default="[]")


def jsonb_dict() -> Any:
    return mapped_column(JSONB, default=dict, server_default="{}")


class Region(Base, TenantMixin, TimestampMixin, VersionMixin):
    __tablename__ = "regions"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(16), default="active")


class Branch(Base, TenantMixin, TimestampMixin, VersionMixin):
    __tablename__ = "branches"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_branches_code"),
        UniqueConstraint("public_code", name="uq_branches_public_code"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    code: Mapped[str] = mapped_column(String(16))
    # globally unique code in the branch poster QR (/b/<public_code>); fixed once printed
    public_code: Mapped[str] = mapped_column(String(24))
    name: Mapped[str] = mapped_column(String(120))
    region_id: Mapped[str | None] = mapped_column(
        ForeignKey("regions.id"), index=True, default=None
    )
    city: Mapped[str | None] = mapped_column(String(80), default=None)
    district: Mapped[str | None] = mapped_column(String(80), default=None)
    search_text: Mapped[str] = mapped_column(
        Text, Computed(SEARCH_EXPRESSION, persisted=True), deferred=True
    )
    address_text: Mapped[str] = mapped_column(Text, default="")
    geo: Mapped[dict[str, float] | None] = mapped_column(JSONB, default=None)
    map_url: Mapped[str | None] = mapped_column(String(500), default=None)
    phone: Mapped[str | None] = mapped_column(String(32), default=None)
    status: Mapped[str] = mapped_column(String(16), default="active")  # active | archived
    code_locked: Mapped[bool] = mapped_column(default=False)  # after the first QR poster
    interviews_on_holidays: Mapped[bool] = mapped_column(default=False)


class StaffAssignment(Base, TenantMixin, TimestampMixin):
    """Branch managers, shift leads and region managers; mirrored as relations in Core ``orgs``."""

    __tablename__ = "staff_assignments"
    __table_args__ = (
        UniqueConstraint("tenant_id", "user_id", "scope_kind", "scope_id", "role", name="uq_staff"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(64), index=True)
    scope_kind: Mapped[str] = mapped_column(String(10))  # branch | region
    scope_id: Mapped[str] = mapped_column(String(40))
    role: Mapped[str] = mapped_column(String(16))  # manager | shift_lead


class ShiftTemplate(Base, TenantMixin, TimestampMixin):
    __tablename__ = "shift_templates"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    branch_id: Mapped[str] = mapped_column(
        ForeignKey("branches.id", ondelete="CASCADE"), index=True
    )
    key: Mapped[str] = mapped_column(String(32))
    name: Mapped[str] = mapped_column(String(60))
    weekdays: Mapped[list[int]] = jsonb_list()
    start: Mapped[time]
    end: Mapped[time]
    includes_night_hours: Mapped[bool] = mapped_column(default=False)


class CapacityTemplate(Base, TenantMixin, TimestampMixin, VersionMixin):
    __tablename__ = "capacity_templates"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    branch_id: Mapped[str] = mapped_column(
        ForeignKey("branches.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(20))  # group_interview | trial_shift
    weekdays: Mapped[list[int]] = jsonb_list()
    start: Mapped[time]
    duration_min: Mapped[int]
    capacity: Mapped[int]
    host_user_ids: Mapped[list[str]] = jsonb_list()
    overbook_cap: Mapped[float | None] = mapped_column(Float, default=None)
    trial_pay: Mapped[int | None] = mapped_column(BigInteger, default=None)  # Rials
    active: Mapped[bool] = mapped_column(default=True)


class BranchClosure(Base, TenantMixin, TimestampMixin):
    """A branch (or, without ``branch_id``, the whole organisation) closed or on short hours."""

    __tablename__ = "branch_closures"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    branch_id: Mapped[str | None] = mapped_column(
        ForeignKey("branches.id", ondelete="CASCADE"), default=None, index=True
    )
    day: Mapped[date]
    kind: Mapped[str] = mapped_column(String(20), default="closure")  # closure | reduced_hours
    start: Mapped[time | None] = mapped_column(default=None)
    end: Mapped[time | None] = mapped_column(default=None)
    name: Mapped[str] = mapped_column(String(120), default="")


class HolidayCalendar(Base):
    """Official holidays per Jalali year as approved by ops (system reference data, no tenant)."""

    __tablename__ = "holiday_calendars"

    jalali_year: Mapped[int] = mapped_column(primary_key=True)
    version: Mapped[str] = mapped_column(String(20))
    days: Mapped[list[dict[str, str]]] = jsonb_list()  # [{date, name}]
    approved_by: Mapped[list[str]] = jsonb_list()
    updated_at: Mapped[datetime] = mapped_column(default=utcnow)


class ReferenceConfig(Base):
    """Versioned ops-owned configuration: lint dictionary additions and legal config overrides."""

    __tablename__ = "reference_configs"

    key: Mapped[str] = mapped_column(String(40), primary_key=True)  # lint_dictionary | legal
    version: Mapped[str] = mapped_column(String(40))
    value: Mapped[dict[str, Any]] = jsonb_dict()
    approved_by: Mapped[list[str]] = jsonb_list()
    updated_at: Mapped[datetime] = mapped_column(default=utcnow)


class Setting(Base, TenantMixin, TimestampMixin):
    """One key of spec §3 "settings", at organisation (``scope_id=''``) or branch level."""

    __tablename__ = "settings"
    __table_args__ = (UniqueConstraint("tenant_id", "scope_id", "key", name="uq_settings_key"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    scope_id: Mapped[str] = mapped_column(String(40), default="")  # "" = organisation
    key: Mapped[str] = mapped_column(String(60))
    value: Mapped[Any] = mapped_column(JSONB)
    version: Mapped[int] = mapped_column(default=1)
    updated_by: Mapped[str | None] = mapped_column(String(64), default=None)


class UserPreference(Base, TenantMixin, TimestampMixin):
    __tablename__ = "user_preferences"
    __table_args__ = (UniqueConstraint("tenant_id", "user_id", name="uq_user_preferences"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(64))
    default_branch_id: Mapped[str | None] = mapped_column(String(40), default=None)
    notifications: Mapped[dict[str, Any]] = jsonb_dict()


class BranchImport(Base, TenantMixin, TimestampMixin):
    __tablename__ = "branch_imports"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    filename: Mapped[str] = mapped_column(String(200))
    rows: Mapped[list[dict[str, Any]]] = jsonb_list()
    status: Mapped[str] = mapped_column(String(16), default="preview")  # preview | committed
    committed_count: Mapped[int] = mapped_column(default=0)
    created_by: Mapped[str] = mapped_column(String(64))


Index("ix_branches_region", Branch.tenant_id, Branch.region_id)
