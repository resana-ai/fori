"""Organisation and branch settings (spec §3 "settings"), one versioned row per group.

Groups: ``scheduling``, ``offer_policy``, ``retention``, ``templates``, ``apply``; branches have
their own ``branch`` group that overrides a few scheduling keys. Reads merge the stored value over
the defaults; writes replace the whole group with ``If-Match`` on its version.
"""

from dataclasses import dataclass
from datetime import time
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from fori_api.concurrency import check_if_match
from fori_api.domain.shifts import parse_time
from fori_api.domain.text import TEMPLATES, TemplateError, validate_template
from fori_api.errors import Problem
from fori_api.ids import new_id
from fori_api.models.org import Branch, Setting


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class QuietHours(Strict):
    start: str = "22:00"
    end: str = "08:00"

    @field_validator("start", "end")
    @classmethod
    def _clock(cls, value: str) -> str:
        t = parse_time(value)
        return f"{t.hour:02d}:{t.minute:02d}"


class SchedulingSettings(Strict):
    quiet_hours: QuietHours = Field(default_factory=QuietHours)
    hold_minutes: int = Field(10, ge=5, le=30)
    waitlist_hold_minutes: int = Field(30, ge=10, le=120)
    booking_cutoff_hours: int = Field(2, ge=0, le=48)
    reschedule_limit: int = Field(2, ge=0, le=5)
    slot_horizon_days: int = Field(14, ge=7, le=28)
    overbook_cap: float = Field(1.25, ge=1.0, le=2.0)
    confirm_24h: bool = True
    reminder_2h: bool = True
    no_show_after_hours: int = Field(3, ge=1, le=24)
    late_grace_minutes: int = Field(15, ge=0, le=60)
    outcome_delay_hours: int = Field(24, ge=0, le=168)
    offer_response_hours: int = Field(48, ge=12, le=168)
    auto_close_on_fill: bool = True
    auto_close_on_deadline: bool = True
    # open a replacement search by itself when an offer is lost; nobody is messaged by it
    replacement_search: bool = True
    replacement_answer_hours: int = Field(12, ge=1, le=72)


class OfferPolicy(Strict):
    sender: Literal["branch_manager", "hq_only"] = "branch_manager"


class RetentionSettings(Strict):
    not_hired_days: int = Field(180, ge=30, le=365)
    documents_days: int = Field(30, ge=7, le=90)
    voice_days: int = Field(30, ge=1, le=30)
    pool_months: int = Field(12, ge=1, le=12)


class TemplateSettings(Strict):
    """Custom message bodies by kind; only the default's variables, mandatory parts kept."""

    bodies: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _valid(self) -> TemplateSettings:
        for kind, body in self.bodies.items():
            try:
                validate_template(kind, body)
            except TemplateError as exc:
                raise ValueError(f"{kind}: {exc}") from exc
        return self


def _bots() -> list[Literal["bale", "telegram"]]:
    return ["bale", "telegram"]


class ApplySettings(Strict):
    sender_name: str | None = Field(None, max_length=60)
    accent: str | None = Field(None, pattern=r"^#[0-9a-fA-F]{6}$")
    logo_file_id: str | None = None
    bot_channels: list[Literal["bale", "telegram"]] = Field(default_factory=_bots)
    default_channels: list[str] = Field(
        default_factory=lambda: ["resana", "own_channel", "board:divar", "qr"]
    )


class BranchSettings(Strict):
    booking_cutoff_hours: int | None = Field(None, ge=0, le=48)
    overbook_cap: float | None = Field(None, ge=1.0, le=2.0)
    interviews_on_holidays: bool = False
    walk_in_enabled: bool = True
    send_link_daily_cap: int = Field(30, ge=0, le=200)


GROUPS: dict[str, type[Strict]] = {
    "scheduling": SchedulingSettings,
    "offer_policy": OfferPolicy,
    "retention": RetentionSettings,
    "templates": TemplateSettings,
    "apply": ApplySettings,
    "branch": BranchSettings,
}


async def _row(session: AsyncSession, group: str, scope_id: str) -> Setting | None:
    return await session.scalar(
        select(Setting).where(Setting.key == group, Setting.scope_id == scope_id)
    )


async def read(session: AsyncSession, group: str, scope_id: str = "") -> tuple[Strict, int]:
    """The group's value (stored over defaults) and its version (0 = never written)."""
    model = GROUPS[group]
    row = await _row(session, group, scope_id)
    if row is None:
        return model(), 0
    return model.model_validate(row.value), row.version


async def write(
    session: AsyncSession,
    *,
    tenant_id: str,
    group: str,
    value: Strict,
    if_match: str | None,
    user_id: str,
    scope_id: str = "",
) -> int:
    row = await _row(session, group, scope_id)
    check_if_match(if_match, row.version if row else 0)
    if row is None:
        row = Setting(
            id=new_id("set"),
            tenant_id=tenant_id,
            scope_id=scope_id,
            key=group,
            value=value.model_dump(mode="json"),
            version=1,
            updated_by=user_id,
        )
        session.add(row)
    else:
        row.value = value.model_dump(mode="json")
        row.version += 1
        row.updated_by = user_id
    await session.flush()
    return row.version


@dataclass(frozen=True, slots=True)
class Effective:
    """Everything a use case needs, resolved for one branch (or the organisation)."""

    scheduling: SchedulingSettings
    offer_policy: OfferPolicy
    retention: RetentionSettings
    templates: dict[str, str]
    apply: ApplySettings
    branch: BranchSettings

    @property
    def quiet(self) -> tuple[time, time]:
        q = self.scheduling.quiet_hours
        return parse_time(q.start), parse_time(q.end)

    @property
    def booking_cutoff_hours(self) -> int:
        override = self.branch.booking_cutoff_hours
        return self.scheduling.booking_cutoff_hours if override is None else override

    @property
    def overbook_cap(self) -> float:
        override = self.branch.overbook_cap
        return self.scheduling.overbook_cap if override is None else override


async def booking_cutoffs(session: AsyncSession, branch_ids: list[str]) -> dict[str, int]:
    """Resolve only the booking windows needed for a listing, in a single tenant-scoped read."""
    query = select(Setting).where(
        or_(
            and_(Setting.key == "scheduling", Setting.scope_id == ""),
            and_(Setting.key == "branch", Setting.scope_id.in_(branch_ids)),
        )
    )
    default = SchedulingSettings().booking_cutoff_hours
    overrides: dict[str, int] = {}
    for row in await session.scalars(query):
        if row.key == "scheduling":
            default = SchedulingSettings.model_validate(row.value).booking_cutoff_hours
        else:
            hours = BranchSettings.model_validate(row.value).booking_cutoff_hours
            if hours is not None:
                overrides[row.scope_id] = hours
    return {branch: overrides.get(branch, default) for branch in branch_ids}


async def effective(session: AsyncSession, branch_id: str | None = None) -> Effective:
    # Resolve a single snapshot per request. Never cache another tenant's settings.
    groups = ("scheduling", "offer_policy", "retention", "templates", "apply")
    scope = and_(Setting.scope_id == "", Setting.key.in_(groups))
    if branch_id:
        scope = or_(scope, and_(Setting.key == "branch", Setting.scope_id == branch_id))
    rows = {row.key: row for row in await session.scalars(select(Setting).where(scope))}
    values: dict[str, Any] = {
        group: GROUPS[group].model_validate(rows[group].value) if group in rows else GROUPS[group]()
        for group in groups
    }
    branch_value = BranchSettings()
    if branch_id:
        if "branch" in rows:
            branch_value = BranchSettings.model_validate(rows["branch"].value)
        else:
            branch = await session.get(Branch, branch_id)
            if branch is not None:
                branch_value = BranchSettings(interviews_on_holidays=branch.interviews_on_holidays)
    templates = values["templates"]
    return Effective(
        scheduling=values["scheduling"],
        offer_policy=values["offer_policy"],
        retention=values["retention"],
        templates=templates.bodies if isinstance(templates, TemplateSettings) else {},
        apply=values["apply"],
        branch=branch_value,
    )


def template_kinds() -> list[str]:
    return sorted(TEMPLATES)


def validate_group(group: str, payload: dict[str, Any]) -> Strict:
    try:
        return GROUPS[group].model_validate(payload)
    except ValueError as exc:
        raise Problem(422, "validation-error", "Invalid input", str(exc)) from exc
