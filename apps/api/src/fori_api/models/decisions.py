"""Human decisions, notes, document requests, offers and human reviews (spec §3, §5)."""

from datetime import date, datetime
from typing import Any

from sqlalchemy import ForeignKey, Index, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from fori_api.db import Base, TenantMixin, TimestampMixin, VersionMixin, utcnow
from fori_api.models.org import jsonb_dict, jsonb_list


class Decision(Base, TenantMixin, TimestampMixin):
    __tablename__ = "decisions"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    application_id: Mapped[str] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), index=True
    )
    branch_id: Mapped[str] = mapped_column(String(40))
    booking_id: Mapped[str | None] = mapped_column(String(40), default=None)
    type: Mapped[str] = mapped_column(String(8))  # offer | trial | hold | reject
    reason_code: Mapped[str | None] = mapped_column(String(24), default=None)
    note: Mapped[str | None] = mapped_column(Text, default=None)
    decided_by: Mapped[str] = mapped_column(String(64))
    decided_at: Mapped[datetime] = mapped_column(default=utcnow)
    previous_status: Mapped[str] = mapped_column(String(16))
    synced_from_offline: Mapped[bool] = mapped_column(default=False)
    undone_at: Mapped[datetime | None] = mapped_column(default=None)
    messaged: Mapped[bool] = mapped_column(default=False)


class Note(Base, TenantMixin, TimestampMixin):
    __tablename__ = "notes"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    application_id: Mapped[str] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), index=True
    )
    author_id: Mapped[str] = mapped_column(String(64))
    body: Mapped[str] = mapped_column(Text, default="")
    voice_file_id: Mapped[str | None] = mapped_column(String(40), default=None)
    transcript_status: Mapped[str] = mapped_column(String(10), default="none")  # none|pending|done


class DocumentRequest(Base, TenantMixin, TimestampMixin, VersionMixin):
    __tablename__ = "document_requests"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    application_id: Mapped[str] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), index=True
    )
    branch_id: Mapped[str] = mapped_column(String(40), index=True)
    # [{item_id, doc_type, files: [{file_id, name, size, scan}], status, expiry_date, review_note}]
    items: Mapped[list[dict[str, Any]]] = jsonb_list()
    requested_by: Mapped[str] = mapped_column(String(64))
    due_at: Mapped[datetime]
    status: Mapped[str] = mapped_column(String(10), default="open")  # open | complete | cancelled
    last_reminded_at: Mapped[datetime | None] = mapped_column(default=None)
    reminders_sent: Mapped[int] = mapped_column(default=0)
    retention_until: Mapped[date | None] = mapped_column(default=None)


class OfferTemplate(Base, TenantMixin, TimestampMixin, VersionMixin):
    __tablename__ = "offer_templates"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    contract_type: Mapped[str] = mapped_column(String(16))
    response_hours: Mapped[int] = mapped_column(default=48)
    body: Mapped[str] = mapped_column(Text, default="")
    is_default: Mapped[bool] = mapped_column(default=False)


class Offer(Base, TenantMixin, TimestampMixin, VersionMixin):
    __tablename__ = "offers"
    __table_args__ = (
        Index(
            "uq_offers_live",
            "application_id",
            unique=True,
            postgresql_where=text("status IN ('draft', 'sent', 'accepted')"),
        ),
        Index("ix_offers_status", "tenant_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    application_id: Mapped[str] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"))
    branch_id: Mapped[str] = mapped_column(String(40), index=True)
    opening_id: Mapped[str] = mapped_column(String(40))
    template_id: Mapped[str | None] = mapped_column(String(40), default=None)
    role_title: Mapped[str] = mapped_column(String(120))
    shift: Mapped[dict[str, Any]] = jsonb_dict()
    pay_enc: Mapped[str] = mapped_column(Text)  # encrypted JSON of the pay, tenant key
    contract_type: Mapped[str] = mapped_column(String(16))
    start_date: Mapped[date]
    response_hours: Mapped[int] = mapped_column(default=48)
    expires_at: Mapped[datetime | None] = mapped_column(default=None)
    status: Mapped[str] = mapped_column(String(10), default="draft")
    created_by: Mapped[str] = mapped_column(String(64))
    sent_by: Mapped[str | None] = mapped_column(String(64), default=None)
    sent_at: Mapped[datetime | None] = mapped_column(default=None)
    channels: Mapped[list[str]] = jsonb_list()
    accepted_at: Mapped[datetime | None] = mapped_column(default=None)
    responded_at: Mapped[datetime | None] = mapped_column(default=None)
    decline_reason: Mapped[str | None] = mapped_column(String(200), default=None)
    start_status: Mapped[str] = mapped_column(String(10), default="pending")
    start_confirmed_at: Mapped[datetime | None] = mapped_column(default=None)
    extended: Mapped[bool] = mapped_column(default=False)
    reminded: Mapped[bool] = mapped_column(default=False)
    batch_id: Mapped[str | None] = mapped_column(String(40), default=None)


class Replacement(Base, TenantMixin, TimestampMixin, VersionMixin):
    """The search for another person when a seat that was taken is free again: an offer was
    declined or ran out, or the person did not start; a manager can also start one by hand."""

    __tablename__ = "replacements"
    __table_args__ = (
        Index(
            "uq_replacements_offer",
            "offer_id",
            unique=True,
            postgresql_where=text("offer_id IS NOT NULL"),
        ),
        Index("ix_replacements_status", "tenant_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    opening_id: Mapped[str] = mapped_column(
        ForeignKey("openings.id", ondelete="CASCADE"), index=True
    )
    branch_id: Mapped[str] = mapped_column(String(40), index=True)
    offer_id: Mapped[str | None] = mapped_column(
        ForeignKey("offers.id", ondelete="SET NULL"), default=None
    )
    reason: Mapped[str] = mapped_column(String(10))  # declined | expired | no_start | manual
    shift_key: Mapped[str] = mapped_column(String(32))
    start_date: Mapped[date]
    seat_free: Mapped[bool] = mapped_column(default=True)
    status: Mapped[str] = mapped_column(String(10), default="open")  # open | filled | closed
    created_by: Mapped[str | None] = mapped_column(String(64), default=None)  # None: Fori itself
    taken_by: Mapped[str | None] = mapped_column(String(40), default=None)  # the application
    new_offer_id: Mapped[str | None] = mapped_column(String(40), default=None)
    closed_at: Mapped[datetime | None] = mapped_column(default=None)


class ReplacementInvite(Base, TenantMixin, TimestampMixin):
    """One person asked whether they take the free seat; the first yes takes it."""

    __tablename__ = "replacement_invites"
    __table_args__ = (
        Index("uq_replacement_invites", "replacement_id", "application_id", unique=True),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    replacement_id: Mapped[str] = mapped_column(ForeignKey("replacements.id", ondelete="CASCADE"))
    application_id: Mapped[str] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), index=True
    )
    facts: Mapped[dict[str, Any]] = jsonb_dict()  # what the manager saw when they asked
    status: Mapped[str] = mapped_column(String(10), default="asked")  # asked | yes | no
    invited_by: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime]
    answered_at: Mapped[datetime | None] = mapped_column(default=None)


class OfferBatch(Base, TenantMixin, TimestampMixin):
    """A reviewed list of offers; also the ``draft_id`` an agent gets back (``requires_human``)."""

    __tablename__ = "offer_batches"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    offer_ids: Mapped[list[str]] = jsonb_list()
    channels: Mapped[list[str]] = jsonb_list()
    created_by_type: Mapped[str] = mapped_column(String(8))  # user | agent
    created_by_id: Mapped[str] = mapped_column(String(64))
    agent: Mapped[str | None] = mapped_column(String(64), default=None)
    status: Mapped[str] = mapped_column(String(10), default="draft")  # draft | sent | discarded
    sent_by: Mapped[str | None] = mapped_column(String(64), default=None)
    sent_at: Mapped[datetime | None] = mapped_column(default=None)
    step_up_ref: Mapped[str | None] = mapped_column(String(80), default=None)


class ReviewRequest(Base, TenantMixin, TimestampMixin):
    __tablename__ = "review_requests"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    application_id: Mapped[str] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), index=True
    )
    reason: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(10), default="open")  # open | resolved | escalated
    due_at: Mapped[datetime]
    reviewer_id: Mapped[str | None] = mapped_column(String(64), default=None)
    answer: Mapped[str | None] = mapped_column(Text, default=None)
    outcome: Mapped[str | None] = mapped_column(String(16), default=None)  # eligible | unchanged
    resolved_at: Mapped[datetime | None] = mapped_column(default=None)
