"""Public API (fori-apply and fori-bot): ad pages, apply sessions, OTP, applications, bookings,
waitlist, documents, offers and the applicant portal. No staff data, no other applicant's data."""

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class AnswerIn(In):
    question_id: str = Field(
        pattern=r"^(legal_age_band|shift_coverage|earliest_start|experience_same_role|"
        r"document:[a-z_]+|custom:[12])$",
        examples=["experience_same_role"],
    )
    value: str | int


class SourceIn(In):
    tracking_code: str | None = Field(None, max_length=12)
    channel: (
        Literal[
            "qr",
            "link",
            "own_channel",
            "resana",
            "board",
            "guided_manual",
            "bot",
            "phone_call",
            "walk_in",
            "referral",
        ]
        | None
    ) = None


class ConsentIn(In):
    notice_version: str = Field(min_length=3, max_length=40, examples=["fori-notice-1405-11"])
    pool_opt_in: bool = False


class ApplicationSubmit(In):
    apply_session_id: str | None = None
    requisition_id: str
    otp_verification: str
    name: str = Field(min_length=2, max_length=80)
    branch_prefs: list[str] = Field(min_length=1, max_length=10)
    shift_availability: list[str] = Field(default_factory=list, max_length=6)
    answers: list[AnswerIn] = Field(default_factory=list, max_length=20)
    source: SourceIn | None = None
    consent: ConsentIn
    grant_id: str | None = Field(None, description="Apply with a Resana profile (explicit grant)")


class VerdictOut(BaseModel):
    branch_id: str
    branch_name: str
    result: Literal["eligible", "not_eligible", "unknown"]
    candidate_text: str
    rule_type: str | None = None


class SlotOut(BaseModel):
    slot_id: str
    branch_id: str
    branch_name: str | None = None
    kind: Literal["group_interview", "trial_shift"]
    starts_at: datetime
    duration_min: int
    display: str
    seats_left: int | None = None
    trial_pay: dict[str, Any] | None = None


class Actions(BaseModel):
    fix_answers: bool
    human_review: bool
    waitlist_branch_ids: list[str]


class ApplicationResult(BaseModel):
    application_id: str
    status: str
    rule_set_version: int
    verdicts: list[VerdictOut]
    slots: list[SlotOut]
    candidate_token: str = Field(description="Portal token: /me/<token>, valid 30 days")
    portal_url: str
    actions: Actions


class FixAnswersIn(In):
    branch_prefs: list[str] | None = Field(None, min_length=1, max_length=10)
    shift_availability: list[str] | None = Field(None, max_length=6)
    answers: list[AnswerIn] = Field(default_factory=list, max_length=20)


class BookingIn(In):
    slot_id: str | None = None
    hold_token: str | None = None


class HoldOut(BaseModel):
    status: Literal["held"] = "held"
    hold_token: str
    hold_expires_at: datetime
    slot: SlotOut


class BookingOut(BaseModel):
    booking_id: str
    status: str
    slot: dict[str, Any]
    branch: dict[str, Any]
    reschedules_left: int
    hold_expires_at: datetime | None = None
    confirmation: str | None = None
    proposed_slot_id: str | None = None
    checkin_code: str | None = Field(None, description="Only once, in this response and the SMS")
    links: dict[str, str] | None = None
    notifications: dict[str, str] | None = None


class ConfirmIn(In):
    answer: Literal["coming", "not_coming", "reschedule"]


class RescheduleIn(In):
    slot_id: str


class MoveAnswerIn(In):
    accept: bool


class WaitlistJoinIn(In):
    branch_id: str
    kind: Literal["group_interview", "trial_shift"] = "group_interview"


class OtpIn(In):
    phone: str = Field(min_length=10, max_length=20, examples=["۰۹۱۲۱۲۳۴۵۶۷"])
    purpose: Literal["apply", "portal", "device", "report"] = "apply"


class OtpOut(BaseModel):
    otp_id: str
    expires_at: datetime
    destination_masked: str


class OtpVerifyIn(In):
    otp_id: str
    code: str = Field(min_length=4, max_length=8)


class OtpVerifyOut(BaseModel):
    otp_verification: str
    expires_at: datetime


class ContactIn(In):
    channel: Literal["bale", "telegram"]
    chat_id: str = Field(min_length=1, max_length=64)
    phone: str = Field(min_length=10, max_length=20)


class ChatIn(In):
    channel: Literal["bale", "telegram"]
    chat_id: str = Field(min_length=1, max_length=64)


class ChatSessionOut(BaseModel):
    candidate_token: str
    application_id: str
    status: str


class SessionIn(In):
    opening_id: str | None = None
    slug: str | None = None
    tracking_code: str | None = Field(None, max_length=12)
    channel: Literal["web", "bale", "telegram"] = "web"


class SessionPatch(In):
    step: str | None = Field(None, max_length=30)
    answers_partial: dict[str, Any] | None = None
    otp_verification: str | None = None
    request_continue_sms: bool = False


class SessionOut(BaseModel):
    id: str
    opening_id: str
    requisition_id: str
    step: str
    answers_partial: dict[str, Any]
    phone_verified: bool
    expires_at: datetime


class BeaconIn(In):
    kind: Literal["view", "apply_start", "step", "otp_sent", "abandon"]
    slug: str | None = Field(None, max_length=80)
    tracking_code: str | None = Field(None, max_length=12)
    step: str | None = Field(None, max_length=30)


class PoolIn(In):
    opt_in: bool


class SelfIdIn(In):
    gender: Literal["woman", "man", "prefer_not"] | None = None
    age_band: Literal["15_17", "18_24", "25_34", "35_44", "45_plus", "prefer_not"] | None = None
    disability: Literal["yes", "no", "prefer_not"] | None = None


class HumanReviewIn(In):
    reason: str = Field("", max_length=1000)


class WithdrawIn(In):
    reason: str | None = Field(None, max_length=200)


class DataRequestIn(In):
    kind: Literal["export", "erase"]
    otp_verification: str


class PortalLinkIn(In):
    otp_verification: str


class DeviceIn(In):
    otp_verification: str


class DeviceOut(BaseModel):
    device_token: str
    expires_at: datetime


class ReportIn(In):
    slug: str | None = Field(None, max_length=80)
    opening_id: str | None = None
    reason: Literal["asks_money", "fake_brand", "discrimination", "other"]
    details: str = Field("", max_length=1000)
    otp_verification: str | None = None


class MessageIn(In):
    text: str = Field(min_length=1, max_length=1000)
    channel: Literal["web", "bale", "telegram"] = "web"
    from_voice: bool = False


class UploadIn(In):
    item_id: str
    filename: str = Field(min_length=1, max_length=200)
    content_type: Literal["image/jpeg", "image/png", "image/heic", "application/pdf"]
    size: int = Field(gt=0, le=10 * 1024 * 1024)


class UploadOut(BaseModel):
    file_id: str
    upload_url: str
    expires_at: datetime


class OfferAnswerIn(In):
    reason: str | None = Field(None, max_length=200)


class ReplacementAnswerIn(In):
    yes: bool


class ReplacementBranch(BaseModel):
    name: str
    address: str
    map_url: str | None


class ReplacementOut(BaseModel):
    state: Literal["open", "yes", "no", "taken", "closed", "late"]
    role_title: str
    branch: ReplacementBranch
    shift_label: str
    pay_display: str
    start_date: date
    start_display: str
    expires_at: datetime


class TransferAnswerIn(In):
    accept: bool
