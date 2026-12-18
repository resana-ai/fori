"""Applications, decisions, notes, outcomes, reviews, slots, bookings, inbox, tasks, sync."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from fori_api.schemas.common import MAX_RIALS, PlausibleDate, PlausibleDatetime
from fori_api.schemas.hiring import DocumentType


class In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ApplicationItem(BaseModel):
    id: str
    applicant_id: str
    first_name: str
    phone_masked: str
    requisition_id: str
    title: str
    branch_prefs: list[dict[str, str]]
    status: str
    eligible_branch_ids: list[str]
    applied_at: datetime
    source_channel: str
    booking: dict[str, Any] | None
    needs_human_check: bool
    pending_outcome: str | None
    order_key: str


class KadrJob(BaseModel):
    id: str
    title: str
    city: str | None = None
    status: Literal["open", "paused"]


class KadrJobPage(BaseModel):
    items: list[KadrJob] = Field(max_length=100)
    next_cursor: str | None = Field(default=None, min_length=1, max_length=512)


class KadrTransferIn(In):
    job_id: str = Field(min_length=3, max_length=64)


class WalkInIn(In):
    kind: Literal["walk_in", "phone_call"]
    phone: str = Field(min_length=10, max_length=20)
    opening_id: str
    slot_id: str | None = Field(None, description="Walk-in: the slot the person attended")


class SendLinkIn(In):
    phone: str = Field(min_length=10, max_length=20)
    opening_id: str


class DecisionIn(In):
    type: Literal["offer", "trial", "hold", "reject"]
    reason_code: (
        Literal[
            "skills_in_interview", "shift_mismatch", "withdrew_in_session", "trial_no_show", "other"
        ]
        | None
    ) = None
    note: str | None = Field(None, max_length=1000)


class DecisionOut(BaseModel):
    id: str
    application_id: str
    type: str
    reason_code: str | None
    decided_by: str
    decided_at: datetime
    previous_status: str
    application_status: str
    undo_until: datetime
    draft_offer_id: str | None = None
    outcome_due_at: datetime | None = None


class BulkIn(In):
    action: Literal["hold", "request_documents", "invite_to_book", "reject"]
    application_ids: list[str] = Field(min_length=1, max_length=100)
    expected_count: int = Field(ge=1, le=100)
    doc_types: list[DocumentType] | None = None
    reason_code: (
        Literal[
            "skills_in_interview", "shift_mismatch", "withdrew_in_session", "trial_no_show", "other"
        ]
        | None
    ) = None
    note: str | None = Field(None, max_length=1000)
    preview: bool = Field(
        False, description="Only list what would happen (required review for reject)"
    )


class BulkOut(BaseModel):
    action: str
    preview: bool
    results: list[dict[str, Any]]


class NoteIn(In):
    body: str = Field("", max_length=1000)
    voice_file_id: str | None = Field(
        None, description="Voice note up to 2 minutes (uploaded first)"
    )

    @model_validator(mode="after")
    def _something(self) -> NoteIn:
        if not (self.body or self.voice_file_id):
            raise ValueError("body or voice_file_id is required")
        return self


class NoteOut(BaseModel):
    id: str
    application_id: str
    author_id: str
    body: str
    voice_file_id: str | None
    transcript_status: str
    created_at: datetime


class DocumentRequestIn(In):
    doc_types: list[DocumentType] = Field(min_length=1, max_length=6)
    due_days: int = Field(3, ge=1, le=14)


class TransferIn(In):
    branch_id: str
    requisition_id: str | None = None


class ReviewResolveIn(In):
    outcome: Literal["eligible", "unchanged"]
    answer: str = Field(min_length=3, max_length=1000)
    branch_ids: list[str] | None = Field(
        None, description="Branches to mark eligible (default all)"
    )


class OutcomeConfirmIn(In):
    application_ids: list[str] = Field(min_length=1, max_length=200)
    expected_count: int = Field(ge=1, le=200)


class UploadIn(In):
    purpose: Literal["voice_note"]
    filename: str = Field(min_length=1, max_length=200)
    content_type: Literal["audio/ogg", "audio/mpeg", "audio/webm", "audio/mp4", "audio/wav"]
    size: int = Field(gt=0, le=5 * 1024 * 1024)


# --- slots and bookings -------------------------------------------------------------------------


class SlotIn(In):
    branch_id: str
    kind: Literal["group_interview", "trial_shift"] = "group_interview"
    starts_at: PlausibleDatetime
    duration_min: int = Field(ge=15, le=600)
    capacity: int = Field(ge=1, le=50)
    host_user_ids: list[str] = Field(default_factory=list, max_length=10)
    trial_pay: int | None = Field(None, ge=0, le=MAX_RIALS)

    @model_validator(mode="after")
    def _trial(self) -> SlotIn:
        if self.kind == "trial_shift" and self.trial_pay is None:
            raise ValueError("a trial shift needs its declared pay (trial_pay)")
        return self


class SlotPatch(In):
    capacity: int | None = Field(None, ge=1, le=50)
    host_user_ids: list[str] | None = Field(None, max_length=10)
    status: Literal["cancelled"] | None = None
    reason: str | None = Field(None, min_length=3, max_length=200)

    @model_validator(mode="after")
    def _reason(self) -> SlotPatch:
        if self.status == "cancelled" and not self.reason:
            raise ValueError("cancelling a slot needs a reason")
        return self


class SlotOut(BaseModel):
    id: str
    branch_id: str
    branch_name: str | None = None
    kind: str
    starts_at: datetime
    display: str
    duration_min: int
    capacity: int
    effective_capacity: int
    booked: int
    confirmed: int
    attended: int
    no_show: int
    call: int
    free: int
    host_user_ids: list[str]
    trial_pay: dict[str, Any] | None
    includes_night: bool
    status: str
    source: str
    version: int


class GenerateIn(In):
    branch_ids: list[str] = Field(min_length=1, max_length=200)
    from_date: PlausibleDate | None = None
    horizon_days: int | None = Field(None, ge=7, le=28)
    dry_run: bool = True


class GenerateOut(BaseModel):
    dry_run: bool
    count: int
    slots: list[dict[str, Any]]


class AttendanceRow(BaseModel):
    booking_id: str | None
    application_id: str | None
    first_name: str
    phone_masked: str
    status: str
    confirmation: str | None
    call_flag: bool
    call_task_id: str | None = None
    late: bool
    checked_in_at: datetime | None
    walk_in: bool = False
    pending_consent: bool = False


class AttendanceOut(BaseModel):
    slot: SlotOut
    rows: list[AttendanceRow]


class CheckInIn(In):
    method: Literal["code", "qr", "manual", "paper"] = "manual"
    code: str | None = Field(None, pattern=r"^[0-9۰-۹]{4}$")
    qr_token: str | None = Field(None, max_length=80)
    at: PlausibleDatetime | None = Field(
        None, description="Real time of a paper-list or offline check-in"
    )


class SlotCheckInIn(In):
    code: str | None = Field(None, pattern=r"^[0-9۰-۹]{4}$")
    qr_token: str | None = Field(None, max_length=80)


class BookingMoveIn(In):
    slot_id: str


class BookingCancelIn(In):
    reason: str = Field(min_length=3, max_length=200)


class BookingRow(BaseModel):
    id: str
    application_id: str
    slot_id: str
    branch_id: str
    starts_at: datetime
    display: str
    status: str
    confirmation: str | None
    call_flag: bool
    late: bool
    checked_in_at: datetime | None
    first_name: str


class OfflineItem(In):
    idempotency_key: str = Field(min_length=8, max_length=80)
    op: Literal["check_in", "decision", "note"]
    client_at: PlausibleDatetime
    booking_id: str | None = None
    application_id: str | None = None
    method: Literal["code", "qr", "manual", "paper"] | None = None
    decision: DecisionIn | None = None
    note: str | None = Field(None, max_length=1000)


class OfflineSyncIn(In):
    device_id: str = Field(min_length=4, max_length=64)
    items: list[OfflineItem] = Field(min_length=1, max_length=200)


class OfflineResult(BaseModel):
    idempotency_key: str
    result: Literal["applied", "duplicate", "conflict"]
    detail: dict[str, Any] = {}


class OfflineSyncOut(BaseModel):
    results: list[OfflineResult]


class WaitlistRow(BaseModel):
    id: str
    branch_id: str
    kind: str
    application_id: str
    first_name: str
    position: int
    status: str
    offer_expires_at: datetime | None
    unanswered_offers: int


class WaitlistRemoveIn(In):
    reason: str = Field(min_length=3, max_length=200)
    requested_by_applicant: bool = Field(description="Removal only at the applicant's own request")


# --- inbox and tasks ----------------------------------------------------------------------------


class ReplyIn(In):
    text: str | None = Field(None, max_length=600)
    template: Literal["address", "documents", "time", "thanks"] | None = None

    @model_validator(mode="after")
    def _one(self) -> ReplyIn:
        if not (self.text or self.template):
            raise ValueError("text or template is required")
        return self


class TaskOut(BaseModel):
    id: str
    kind: str
    ref: str
    title: str
    branch_id: str | None
    assignee_id: str | None
    due_at: datetime
    status: str
    overdue: bool
    snoozed_until: datetime | None
    data: dict[str, Any]


class TaskCompleteIn(In):
    note: str | None = Field(None, max_length=300)
