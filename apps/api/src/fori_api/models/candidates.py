"""Applicants and applications, verdicts, apply sessions, OTP proofs and one-purpose tokens.

Personal data is minimal: a name, the mobile number encrypted with the tenant key plus two keyed
hashes (tenant-scoped for de-duplication, global for "send me my portal link"), structured answers
and the legal age band — never a birth date, national id or address (spec §5, §10).
"""

from datetime import date, datetime
from typing import Any

from sqlalchemy import ForeignKey, Index, String, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from fori_api.db import Base, TenantMixin, TimestampMixin, VersionMixin, utcnow
from fori_api.models.org import jsonb_dict, jsonb_list


class Applicant(Base, TenantMixin, TimestampMixin):
    __tablename__ = "applicants"
    __table_args__ = (UniqueConstraint("tenant_id", "phone_hash", name="uq_applicants_phone"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    phone_hash: Mapped[str] = mapped_column(String(64))
    phone_lookup: Mapped[str] = mapped_column(String(64), index=True)
    phone_enc: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(String(120))
    resana_user_id: Mapped[str | None] = mapped_column(String(64), default=None)
    channel_refs: Mapped[list[dict[str, str]]] = jsonb_list()  # [{channel, chat_id}]
    stopped_channels: Mapped[list[str]] = jsonb_list()  # /stop or core.contact.unsubscribed
    legal_age_band: Mapped[str] = mapped_column(String(16))
    pool_opt_in: Mapped[bool] = mapped_column(default=False)
    pool_until: Mapped[date | None] = mapped_column(default=None)
    retention_until: Mapped[date | None] = mapped_column(default=None)
    anonymized_at: Mapped[datetime | None] = mapped_column(default=None)


class Application(Base, TenantMixin, TimestampMixin, VersionMixin):
    __tablename__ = "applications"
    __table_args__ = (
        Index(
            "uq_applications_active",
            "applicant_id",
            "requisition_id",
            unique=True,
            postgresql_where=text("status NOT IN ('hired', 'rejected', 'withdrawn')"),
        ),
        Index("ix_applications_queue", "requisition_id", "status", "applied_at"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    applicant_id: Mapped[str] = mapped_column(ForeignKey("applicants.id", ondelete="CASCADE"))
    requisition_id: Mapped[str] = mapped_column(ForeignKey("requisitions.id"), index=True)
    branch_prefs: Mapped[list[str]] = jsonb_list()
    shift_availability: Mapped[list[str]] = jsonb_list()
    answers: Mapped[dict[str, Any]] = jsonb_dict()
    source_channel: Mapped[str] = mapped_column(String(16), default="link")
    publication_id: Mapped[str | None] = mapped_column(String(40), default=None, index=True)
    tracking_code: Mapped[str | None] = mapped_column(String(12), default=None)
    referral_ref: Mapped[str | None] = mapped_column(String(64), default=None)
    status: Mapped[str] = mapped_column(String(16), default="submitted")
    applied_at: Mapped[datetime] = mapped_column(default=utcnow)
    apply_duration_s: Mapped[int | None] = mapped_column(default=None)
    notice_version: Mapped[str] = mapped_column(String(40), default="")
    consent_ref: Mapped[str | None] = mapped_column(String(64), default=None)
    resana_application_id: Mapped[str | None] = mapped_column(String(64), default=None)
    grant_id: Mapped[str | None] = mapped_column(String(64), default=None)
    verdicts: Mapped[list[dict[str, Any]]] = jsonb_list()
    rule_set_version: Mapped[int] = mapped_column(default=0)
    order_key: Mapped[str] = mapped_column(String(200), default="")
    answers_fixed: Mapped[bool] = mapped_column(default=False)
    reschedules_used: Mapped[int] = mapped_column(default=0)
    rebook_allowed: Mapped[bool] = mapped_column(default=False)
    invites_to_book: Mapped[int] = mapped_column(default=0)
    interviewed_once: Mapped[bool] = mapped_column(default=False)
    pending_outcome: Mapped[str | None] = mapped_column(String(16), default=None)  # queued | ready
    outcome_due_at: Mapped[datetime | None] = mapped_column(default=None)
    needs_human_check: Mapped[bool] = mapped_column(default=False)  # after a rule re-evaluation
    # a branch's proposal to move to another branch or requisition, executed only if accepted
    transfer_offer: Mapped[dict[str, Any] | None] = mapped_column(JSONB, default=None)
    withdrawn_reason: Mapped[str | None] = mapped_column(String(40), default=None)
    labels: Mapped[list[str]] = jsonb_list()  # e.g. onboarding_completed (Pazira)
    status_changed_at: Mapped[datetime] = mapped_column(default=utcnow)


class EligibilityResult(Base, TenantMixin, TimestampMixin):
    __tablename__ = "eligibility_results"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    application_id: Mapped[str] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), index=True
    )
    rule_set_version: Mapped[int]
    verdicts: Mapped[list[dict[str, Any]]] = jsonb_list()
    order_key: Mapped[str] = mapped_column(String(200), default="")
    evaluated_at: Mapped[datetime] = mapped_column(default=utcnow)
    trigger: Mapped[str] = mapped_column(String(20), default="submit")  # submit | fix | reevaluate


class ApplySession(Base, TenantMixin, TimestampMixin):
    __tablename__ = "apply_sessions"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    opening_id: Mapped[str] = mapped_column(String(40))
    requisition_id: Mapped[str] = mapped_column(String(40))
    tracking_code: Mapped[str | None] = mapped_column(String(12), default=None)
    phone_hash: Mapped[str | None] = mapped_column(String(64), default=None)
    step: Mapped[str] = mapped_column(String(30), default="start")
    answers_partial: Mapped[dict[str, Any]] = jsonb_dict()
    channel: Mapped[str] = mapped_column(String(10), default="web")
    expires_at: Mapped[datetime]
    submitted_at: Mapped[datetime | None] = mapped_column(default=None)


class OtpChallenge(Base):
    """A code sent through Core ``comms``; system table (the person has no organisation yet)."""

    __tablename__ = "otp_challenges"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)  # Core's otp id
    phone_lookup: Mapped[str] = mapped_column(String(64), index=True)
    phone_enc: Mapped[str] = mapped_column(Text)
    purpose: Mapped[str] = mapped_column(String(16))
    ip_hash: Mapped[str] = mapped_column(String(64), index=True)
    prefix: Mapped[str] = mapped_column(String(8), index=True)  # +98912 — SMS-pumping detection
    created_at: Mapped[datetime] = mapped_column(default=utcnow, index=True)
    expires_at: Mapped[datetime]
    verified_at: Mapped[datetime | None] = mapped_column(default=None)


class OtpVerification(Base):
    """Proof that a person controls a mobile number (``otv_…``), single use, 30 minutes."""

    __tablename__ = "otp_verifications"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    phone_lookup: Mapped[str] = mapped_column(String(64), index=True)
    phone_enc: Mapped[str] = mapped_column(Text)
    channel: Mapped[str] = mapped_column(String(10), default="web")  # web | bale | telegram
    chat_id: Mapped[str | None] = mapped_column(String(64), default=None)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    expires_at: Mapped[datetime]
    used_at: Mapped[datetime | None] = mapped_column(default=None)


class CandidateToken(Base, TenantMixin):
    """A one-purpose SMS link token; only its SHA-256 hash is stored."""

    __tablename__ = "candidate_tokens"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    application_id: Mapped[str] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), index=True
    )
    purpose: Mapped[str] = mapped_column(String(12))
    ref_id: Mapped[str | None] = mapped_column(String(40), default=None)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    expires_at: Mapped[datetime]
    used_at: Mapped[datetime | None] = mapped_column(default=None)


class SelfId(Base, TenantMixin, TimestampMixin):
    """Voluntary self-identification for aggregate fairness monitoring only; encrypted."""

    __tablename__ = "self_ids"
    __table_args__ = (UniqueConstraint("application_id", name="uq_self_ids_application"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    application_id: Mapped[str] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"))
    data_enc: Mapped[str] = mapped_column(Text)
    consent_ref: Mapped[str | None] = mapped_column(String(64), default=None)
    retention_until: Mapped[date]


class ReferralInvite(Base, TenantMixin, TimestampMixin):
    __tablename__ = "referral_invites"
    __table_args__ = (UniqueConstraint("referral_ref", name="uq_referral_ref"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    requisition_id: Mapped[str] = mapped_column(String(40))
    branch_id: Mapped[str | None] = mapped_column(String(40), default=None)
    referral_ref: Mapped[str] = mapped_column(String(64))
    phone_hash: Mapped[str | None] = mapped_column(String(64), default=None)
    status: Mapped[str] = mapped_column(String(10), default="sent")  # sent | applied | expired
    application_id: Mapped[str | None] = mapped_column(String(40), default=None)
    tracking_code: Mapped[str] = mapped_column(String(12))
    expires_at: Mapped[datetime]
