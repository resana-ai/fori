"""Requisitions, rules and lint, openings, publications, role templates and policy reviews."""

from datetime import date, datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from fori_api.domain.rules import DOCUMENT_TYPES, ORDERING_KEYS
from fori_api.domain.shifts import parse_time
from fori_api.schemas.common import MAX_RIALS, LinkHost, PlausibleDate

CLOCK = r"^\d{1,2}:\d{2}$"
WEB = r"^https?://\S+$"
EmploymentType = Literal["full_time", "part_time", "seasonal", "temporary"]
PayPeriod = Literal["hourly", "daily", "monthly"]
DocumentType = Literal[
    "national_id_card",
    "health_card",
    "no_criminal_record",
    "education_certificate",
    "insurance_record",
    "work_permit",
]
Channel = str  # resana | own_channel | board:<provider> | guided_manual | qr


class In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class PayIn(In):
    min: int = Field(ge=0, le=MAX_RIALS, description="Whole Rials", examples=[125_000_000])
    max: int | None = Field(
        None, ge=0, le=MAX_RIALS, description="Whole Rials; omit for a single amount"
    )
    period: PayPeriod
    insurance: bool
    basis: str | None = Field(
        None, max_length=200, description="Declared basis when below the legal minimum"
    )


class Money(BaseModel):
    amount: int
    currency: Literal["IRR"] = "IRR"


type PayWarning = Literal["too_low", "too_high"]


class PayOut(BaseModel):
    min: Money
    max: Money | None
    period: PayPeriod
    insurance: bool
    basis: str | None
    display: str = Field(description="Persian display in Toman, e.g. ۱۲٬۵۰۰٬۰۰۰ تومان ماهانه")
    warning: PayWarning | None = Field(
        None, description="The amount is unusual for its period; it may miss a unit or be in Rials"
    )


class ShiftIn(In):
    key: str | None = Field(None, pattern=r"^[a-z0-9_]{1,32}$")
    name: str = Field(min_length=1, max_length=60)
    weekdays: list[int] = Field(min_length=1, max_length=7, description="Saturday = 0")
    start: str = Field(pattern=CLOCK)
    end: str = Field(pattern=CLOCK)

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


class ShiftOut(BaseModel):
    key: str
    name: str
    weekdays: list[int]
    start: str
    end: str
    includes_night_hours: bool


class AllocationIn(In):
    branch_id: str
    headcount: int = Field(ge=1, le=500)


class RuleIn(In):
    type: str = Field(examples=["shift_coverage"])
    params: dict[str, Any] = Field(default_factory=dict)
    branch_ids: list[str] | None = None
    candidate_text: str | None = Field(None, max_length=300)


class RequisitionIn(In):
    title: str | None = Field(None, min_length=2, max_length=120)
    role_template_id: str | None = None
    description: str = Field("", max_length=2000)
    employment_type: EmploymentType
    pay: PayIn
    shifts: list[ShiftIn] = Field(default_factory=list, max_length=6)
    required_documents: list[DocumentType] = Field(default_factory=list, max_length=6)
    deadline: PlausibleDate | None = None
    allocations: list[AllocationIn] = Field(min_length=1, max_length=200)
    rules: list[RuleIn] | None = Field(None, max_length=20)
    ordering: list[str] | None = None
    channels: list[Channel] | None = Field(None, max_length=8)

    @model_validator(mode="after")
    def _title_or_template(self) -> RequisitionIn:
        if not (self.title or self.role_template_id):
            raise ValueError("title or role_template_id is required")
        branch_ids = [a.branch_id for a in self.allocations]
        if len(set(branch_ids)) != len(branch_ids):
            raise ValueError("each branch appears once in allocations")
        return self


class RequisitionPatch(In):
    title: str | None = Field(None, min_length=2, max_length=120)
    description: str | None = Field(None, max_length=2000)
    employment_type: EmploymentType | None = None
    pay: PayIn | None = None
    shifts: list[ShiftIn] | None = Field(None, min_length=1, max_length=6)
    required_documents: list[DocumentType] | None = None
    deadline: PlausibleDate | None = None
    channels: list[Channel] | None = Field(None, max_length=8)
    pay_confirmed: bool | None = Field(
        None, description="Re-approve the pay of a copied requisition"
    )


class OpeningSummary(BaseModel):
    id: str
    branch_id: str
    branch_name: str
    headcount: int
    filled_count: int
    status: str
    slug: str
    suspended: bool


class LintFinding(BaseModel):
    severity: Literal["block", "warn"]
    category: str
    field: str
    term: str
    suggestion: str


class RequisitionOut(BaseModel):
    id: str
    title: str
    description: str
    role_template: str | None
    employment_type: str
    pay: PayOut
    pay_issues: list[str]
    pay_confirmed: bool
    shifts: list[ShiftOut]
    required_documents: list[str]
    deadline: date | None
    status: Literal["draft", "open", "paused", "filled", "closed"]
    rule_set_version: int
    channels: list[str]
    lint_findings: list[LintFinding]
    openings: list[OpeningSummary]
    created_via: str
    copied_from: str | None
    opened_at: datetime | None
    closed_at: datetime | None
    close_reason: str | None
    version: int
    created_at: datetime


class RequisitionListItem(BaseModel):
    id: str
    title: str
    status: str
    employment_type: str
    branches: int
    headcount: int
    filled: int
    deadline: date | None
    opened_at: datetime | None
    created_at: datetime


class RulesIn(In):
    rules: list[RuleIn] = Field(default_factory=list, max_length=20)
    ordering: list[str] | None = Field(None, description=f"Only {', '.join(ORDERING_KEYS)}")


class RuleOut(BaseModel):
    type: str
    params: dict[str, Any]
    branch_ids: list[str] | None
    candidate_text: str
    platform: bool = Field(description="Platform rule (legal age); cannot be removed")


class RuleSetOut(BaseModel):
    requisition_id: str
    version: int
    rules: list[RuleOut]
    ordering: list[str]
    lint_findings: list[LintFinding]
    lint_version: str
    approved_by: str | None
    created_at: datetime


class RuleImpact(BaseModel):
    index: int
    type: str
    candidate_text: str
    excluded: int | None = Field(description="None = not enough data (fewer than 10 applicants)")


class RulesPreviewOut(BaseModel):
    window_days: int = 90
    applicants: int
    enough_data: bool
    impact: list[RuleImpact]


class LintIn(In):
    title: str | None = Field(None, max_length=120)
    description: str | None = Field(None, max_length=2000)
    rules: list[RuleIn] | None = Field(None, max_length=20)


class LintOut(BaseModel):
    dictionary_version: str
    findings: list[LintFinding]
    blocking: int


class AdPreviewIn(In):
    polish: bool = False
    branch_ids: list[str] | None = None
    channels: list[Channel] | None = None


class AdPreviewItem(BaseModel):
    branch_id: str
    channel: str
    text: str
    polished: str | None = None
    changed_lines: list[str] = []
    match_ok: bool | None = Field(
        None, description="Every number, date and address of the source kept (None = not polished)"
    )


class AdPreviewOut(BaseModel):
    items: list[AdPreviewItem]


class ReevaluateIn(In):
    dry_run: bool = True


class ReevaluateOut(BaseModel):
    dry_run: bool
    rule_set_version: int
    evaluated: int
    changed: int
    to_eligible: int
    to_not_eligible: int
    to_needs_review: int
    flagged_bookings: int


class AllocationsIn(In):
    items: list[AllocationIn] = Field(min_length=1, max_length=200)
    reason: str = Field("", max_length=200)


class AllocationChangeOut(BaseModel):
    branch_id: str
    from_headcount: int
    to_headcount: int
    changed_by: str
    reason: str
    at: datetime


class AllocationsOut(BaseModel):
    openings: list[OpeningSummary]
    history: list[AllocationChangeOut]
    reopen_tasks: int = 0


class PolicyReviewIn(In):
    condition: str = Field(min_length=3, max_length=200, examples=["فقط بانوان (بخش ویژه‌ی بانوان)"])
    legal_basis: str = Field(min_length=10, max_length=2000)


class PolicyReviewOut(BaseModel):
    id: str
    requisition_id: str
    condition: str
    legal_basis: str
    status: Literal["pending", "approved", "rejected"]
    requested_by: str
    reviewer_id: str | None
    decided_at: datetime | None
    note: str | None
    created_at: datetime


class RoleTemplateIn(In):
    title: str = Field(min_length=2, max_length=120)
    default_shifts: list[ShiftIn] = Field(default_factory=list, max_length=6)
    default_documents: list[DocumentType] = Field(default_factory=list)
    default_rules: list[RuleIn] = Field(default_factory=list, max_length=20)


class RoleTemplatePatch(In):
    title: str | None = Field(None, min_length=2, max_length=120)
    default_shifts: list[ShiftIn] | None = Field(None, max_length=6)
    default_documents: list[DocumentType] | None = None
    default_rules: list[RuleIn] | None = Field(None, max_length=20)


class RoleTemplateOut(BaseModel):
    id: str
    system: bool
    title: str
    default_shifts: list[dict[str, Any]]
    default_documents: list[str]
    default_rules: list[dict[str, Any]]
    lint_version: str
    lint_findings: list[LintFinding] = []
    version: int = 1


class PublicationOut(BaseModel):
    id: str
    opening_id: str
    channel: str
    mode: Literal["resana", "own_channel", "api", "companion", "guided_manual", "qr"]
    status: str
    tracking_code: str
    short_link: str
    external_url: str | None
    links: dict[str, str] = Field(
        default_factory=dict,
        description="A board ad posted by the browser companion: manage_url and applicants_url",
    )
    synced_at: datetime | None = Field(None, description="When the ad's applicants were last read")
    views: int
    starts: int
    applies: int
    declared_cost: Money | None
    posted_at: datetime | None
    removed_at: datetime | None
    error: str | None
    version: int


class OpeningOut(BaseModel):
    id: str
    requisition_id: str
    title: str
    branch: dict[str, Any]
    headcount: int
    filled_count: int
    status: str
    suspended: bool
    slug: str
    public_url: str
    published_at: datetime | None
    closed_at: datetime | None
    close_reason: str | None
    poster_stale: bool
    free_seats_7d: int
    publications: list[PublicationOut]
    version: int


class OpeningListItem(BaseModel):
    opening_id: str
    requisition_id: str
    title: str
    branch: dict[str, Any]
    headcount: int
    filled_count: int
    free_seats_7d: int
    publications: list[dict[str, str]]
    status: str


class OpeningPatch(In):
    headcount: int | None = Field(None, ge=1, le=500)
    status: Literal["open", "paused", "closed"] | None = None


class AddPublicationIn(In):
    channel: Channel
    mode: Literal["companion", "guided_manual"] | None = Field(
        None,
        description="For a job board: posted by the paired browser (default) or, only when asked "
        "for by name, by hand with a text pack",
    )


class PublicationPatch(In):
    declared_cost: int | None = Field(None, ge=0, le=MAX_RIALS, description="Rials paid for the ad")
    external_url: Annotated[str, Field(max_length=500, pattern=WEB), LinkHost] | None = None


class MarkPostedIn(In):
    external_url: Annotated[str, Field(max_length=500, pattern=WEB), LinkHost]


class GuidedPackOut(BaseModel):
    publication_id: str
    title: str
    body: str
    category: str
    tracking_code: str
    short_link: str
    checklist: list[str]


class CompanionTaskOut(BaseModel):
    id: str
    publication_id: str | None
    kind: str
    provider: str
    status: str
    progress: str | None = None
    attention: dict[str, Any] | None = None
    error: str | None = None
    created_at: datetime | None = None


class OpeningCompanionOut(BaseModel):
    available: bool = Field(description="False when Resana Core could not be asked")
    status: dict[str, Any] | None = Field(
        None, description="Browsers paired with the company: devices, online, open_tasks"
    )
    tasks: list[CompanionTaskOut]


class SyncOut(BaseModel):
    publication_id: str
    queued: bool
    task_id: str


class ChannelOut(BaseModel):
    channel: str
    mode: str
    name: str
    available: bool
    connection_id: str | None = None
    note: str | None = None
    companion: dict[str, Any] | None = Field(
        None, description="Browsers paired with the company and their open work (job boards)"
    )


DOCUMENT_CHOICES = sorted(DOCUMENT_TYPES)
