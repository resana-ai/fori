"""Branches, regions, shift and capacity templates, closures, staff, imports and holidays."""

from datetime import date, datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from fori_api.domain.shifts import duration_minutes, overlaps_night, parse_time
from fori_api.schemas.common import MAX_RIALS, LinkHost, PlausibleDate, kept

CODE = r"^[A-Za-z0-9-]{2,16}$"
MAP_URL = r"^(https?://\S+|geo:-?\d+(\.\d+)?,-?\d+(\.\d+)?)$"
CLOCK = r"^\d{1,2}:\d{2}$"


class In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Geo(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)


class BranchIn(In):
    code: str = Field(pattern=CODE, examples=["SDG-01"])
    name: str = Field(min_length=1, max_length=120, examples=["صادقیه"])
    region_id: str | None = None
    city: str | None = Field(None, max_length=80)
    district: str | None = Field(None, max_length=80)
    address_text: str = Field(min_length=3, max_length=500)
    geo: Geo | None = None
    map_url: Annotated[str, Field(pattern=MAP_URL, max_length=500), LinkHost] | None = None
    phone: str | None = Field(None, max_length=32)


class BranchPatch(In):
    code: str | None = Field(None, pattern=CODE)
    name: str | None = Field(None, min_length=1, max_length=120)
    region_id: str | None = None
    city: str | None = Field(None, max_length=80)
    district: str | None = Field(None, max_length=80)
    address_text: str | None = Field(None, min_length=3, max_length=500)
    geo: Geo | None = None
    map_url: Annotated[str, Field(pattern=MAP_URL, max_length=500), LinkHost] | None = None
    phone: str | None = Field(None, max_length=32)

    _kept = field_validator("code", "name", "address_text")(kept)


class BranchOut(BaseModel):
    id: str
    code: str
    public_code: str = Field(description="Code in the branch poster QR: /b/<public_code>")
    name: str
    region_id: str | None
    city: str | None
    district: str | None
    address_text: str
    geo: Geo | None
    map_url: str | None
    phone: str | None
    status: Literal["active", "archived"]
    code_locked: bool
    interviews_on_holidays: bool
    managers: list[str] = []
    shift_leads: list[str] = []
    version: int
    created_at: datetime


class ShiftTemplateIn(In):
    key: str = Field(pattern=r"^[a-z0-9_]{1,32}$", examples=["morning"])
    name: str = Field(min_length=1, max_length=60, examples=["صبح"])
    weekdays: list[int] = Field(min_length=1, max_length=7, description="Saturday = 0")
    start: str = Field(pattern=CLOCK, examples=["07:00"])
    end: str = Field(pattern=CLOCK, examples=["15:00"])

    @field_validator("weekdays")
    @classmethod
    def _weekdays(cls, value: list[int]) -> list[int]:
        if any(not 0 <= d <= 6 for d in value) or len(set(value)) != len(value):
            raise ValueError("weekdays are distinct numbers 0 (Saturday) to 6 (Friday)")
        return sorted(value)

    @field_validator("start", "end")
    @classmethod
    def _clock(cls, value: str) -> str:
        t = parse_time(value)
        return f"{t.hour:02d}:{t.minute:02d}"


class ShiftTemplateOut(BaseModel):
    id: str
    key: str
    name: str
    weekdays: list[int]
    start: str
    end: str
    includes_night_hours: bool = Field(description="Overlaps 22:00–06:00; cannot be switched off")
    young_worker_allowed: bool


class ShiftTemplatesIn(In):
    items: list[ShiftTemplateIn] = Field(max_length=12)

    @model_validator(mode="after")
    def _unique(self) -> ShiftTemplatesIn:
        keys = [s.key for s in self.items]
        if len(set(keys)) != len(keys):
            raise ValueError("shift keys must be unique")
        return self


class CapacityTemplateIn(In):
    id: str | None = None
    kind: Literal["group_interview", "trial_shift"]
    weekdays: list[int] = Field(min_length=1, max_length=7)
    start: str = Field(pattern=CLOCK)
    duration_min: int = Field(ge=15, le=600)
    capacity: int = Field(ge=1, le=50)
    host_user_ids: list[str] = Field(default_factory=list, max_length=10)
    overbook_cap: float | None = Field(None, ge=1.0, le=2.0)
    trial_pay: int | None = Field(
        None, ge=0, le=MAX_RIALS, description="Rials; required for trial shifts"
    )
    active: bool = True

    @field_validator("weekdays")
    @classmethod
    def _weekdays(cls, value: list[int]) -> list[int]:
        if any(not 0 <= d <= 6 for d in value) or len(set(value)) != len(value):
            raise ValueError("weekdays are distinct numbers 0 (Saturday) to 6 (Friday)")
        return sorted(value)

    @field_validator("start")
    @classmethod
    def _clock(cls, value: str) -> str:
        t = parse_time(value)
        return f"{t.hour:02d}:{t.minute:02d}"

    @model_validator(mode="after")
    def _trial_pay(self) -> CapacityTemplateIn:
        if self.kind == "trial_shift" and self.trial_pay is None:
            raise ValueError("a trial shift needs its declared pay (trial_pay)")
        return self


class CapacityTemplateOut(BaseModel):
    id: str
    kind: str
    weekdays: list[int]
    start: str
    duration_min: int
    capacity: int
    host_user_ids: list[str]
    overbook_cap: float | None
    trial_pay: int | None
    active: bool
    includes_night_hours: bool


class CapacityTemplatesIn(In):
    items: list[CapacityTemplateIn] = Field(max_length=40)

    @model_validator(mode="after")
    def _unique_times(self) -> CapacityTemplatesIn:
        # The rolling planner reserves a single slot per branch and start time,
        # regardless of kind. A duplicate would be silently dropped at generation.
        starts: set[tuple[int, str]] = set()
        for item in self.items:
            if item.active:
                for day in item.weekdays:
                    key = (day, item.start)
                    if key in starts:
                        raise ValueError("active templates cannot share a weekday and start time")
                    starts.add(key)
        return self


class CapacityTemplatesOut(BaseModel):
    items: list[CapacityTemplateOut]
    editable: bool = Field(False, description="This caller can change capacity at this branch")
    slots_created: int = 0
    slots_removed: int = 0


class ClosureIn(In):
    day: PlausibleDate
    kind: Literal["closure", "reduced_hours"] = "closure"
    start: str | None = Field(None, pattern=CLOCK, description="Open hours on a reduced day")
    end: str | None = Field(None, pattern=CLOCK)
    name: str = Field("", max_length=120)

    @field_validator("start", "end")
    @classmethod
    def _clock(cls, value: str | None) -> str | None:
        if value is None:
            return None
        t = parse_time(value)  # a full closure ignores its hours, but they are still stored
        return f"{t.hour:02d}:{t.minute:02d}"

    @model_validator(mode="after")
    def _hours(self) -> ClosureIn:
        if self.kind == "reduced_hours":
            if not (self.start and self.end):
                raise ValueError("reduced hours need start and end")
            if duration_minutes(parse_time(self.start), parse_time(self.end)) <= 0:
                raise ValueError("end must be after start")
        return self


class ClosureOut(BaseModel):
    id: str
    branch_id: str | None
    day: date
    kind: str
    start: str | None
    end: str | None
    name: str
    slots_cancelled: int = 0


class StaffIn(In):
    managers: list[str] = Field(default_factory=list, max_length=20)
    shift_leads: list[str] = Field(default_factory=list, max_length=50)


class StaffOut(BaseModel):
    managers: list[str]
    shift_leads: list[str]


class RegionIn(In):
    name: str = Field(min_length=1, max_length=120)
    manager_user_ids: list[str] = Field(default_factory=list, max_length=20)


class RegionPatch(In):
    name: str | None = Field(None, min_length=1, max_length=120)
    manager_user_ids: list[str] | None = Field(None, max_length=20)
    status: Literal["active", "archived"] | None = None


class RegionOut(BaseModel):
    id: str
    name: str
    status: str
    manager_user_ids: list[str]
    branch_count: int
    version: int


class ImportRowOut(BaseModel):
    row: int
    data: dict[str, Any]
    errors: list[str]
    ok: bool


class ImportOut(BaseModel):
    id: str
    filename: str
    status: Literal["preview", "committed"]
    rows: list[ImportRowOut]
    ok_count: int
    error_count: int
    committed_count: int


class HolidayOut(BaseModel):
    date: date
    name: str
    kind: str = "official_holiday"


class HolidaysOut(BaseModel):
    year: int
    calendar_version: str
    days: list[HolidayOut]


def shift_out(row: Any) -> ShiftTemplateOut:
    return ShiftTemplateOut(
        id=row.id,
        key=row.key,
        name=row.name,
        weekdays=list(row.weekdays),
        start=f"{row.start:%H:%M}",
        end=f"{row.end:%H:%M}",
        includes_night_hours=row.includes_night_hours,
        young_worker_allowed=not row.includes_night_hours,
    )


def capacity_out(row: Any) -> CapacityTemplateOut:
    from datetime import datetime as dt
    from datetime import timedelta

    end = (dt.combine(date(2000, 1, 1), row.start) + timedelta(minutes=row.duration_min)).time()
    return CapacityTemplateOut(
        id=row.id,
        kind=row.kind,
        weekdays=list(row.weekdays),
        start=f"{row.start:%H:%M}",
        duration_min=row.duration_min,
        capacity=row.capacity,
        host_user_ids=list(row.host_user_ids),
        overbook_cap=row.overbook_cap,
        trial_pay=row.trial_pay,
        active=row.active,
        includes_night_hours=overlaps_night(row.start, end),
    )
