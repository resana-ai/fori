"""Slots, bookings, the waitlist and the scheduled-message queue (spec §3, §4 fori-scheduler, §5).

PostgreSQL is the source of truth for holds and bookings: a hold locks the slot row and counts
active bookings against the effective capacity, so a slot can never be overbooked (ADR 0010).
"""

from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, ForeignKey, Index, Sequence, String, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from fori_api.db import Base, TenantMixin, TimestampMixin, VersionMixin
from fori_api.models.org import jsonb_list

WAITLIST_POSITION = Sequence("waitlist_position_seq")


class Slot(Base, TenantMixin, TimestampMixin, VersionMixin):
    __tablename__ = "slots"
    __table_args__ = (
        UniqueConstraint("tenant_id", "branch_id", "kind", "starts_at", name="uq_slots_time"),
        Index("ix_slots_branch_time", "branch_id", "starts_at"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    branch_id: Mapped[str] = mapped_column(ForeignKey("branches.id"))
    kind: Mapped[str] = mapped_column(String(20))  # group_interview | trial_shift
    starts_at: Mapped[datetime]
    duration_min: Mapped[int]
    capacity: Mapped[int]
    effective_capacity: Mapped[int]
    booked_count: Mapped[int] = mapped_column(default=0)  # active bookings, kept in step on writes
    host_user_ids: Mapped[list[str]] = jsonb_list()
    trial_pay: Mapped[int | None] = mapped_column(BigInteger, default=None)
    status: Mapped[str] = mapped_column(String(12), default="open")  # open | cancelled
    source: Mapped[str] = mapped_column(String(10), default="manual")  # template | manual
    template_id: Mapped[str | None] = mapped_column(String(40), default=None)
    includes_night: Mapped[bool] = mapped_column(default=False)
    cancel_reason: Mapped[str | None] = mapped_column(String(200), default=None)


class Booking(Base, TenantMixin, TimestampMixin, VersionMixin):
    __tablename__ = "bookings"
    __table_args__ = (
        Index(
            "uq_bookings_active",
            "application_id",
            unique=True,
            postgresql_where=text("status IN ('held', 'booked', 'confirmed')"),
        ),
        Index("ix_bookings_slot", "slot_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    slot_id: Mapped[str] = mapped_column(ForeignKey("slots.id"))
    application_id: Mapped[str] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(String(12), default="held")
    hold_expires_at: Mapped[datetime | None] = mapped_column(default=None)
    hold_token_hash: Mapped[str | None] = mapped_column(String(64), default=None)
    confirmation_asked_at: Mapped[datetime | None] = mapped_column(default=None)
    confirmation_answer: Mapped[str | None] = mapped_column(String(12), default=None)
    checkin_code_hash: Mapped[str | None] = mapped_column(String(64), default=None)
    checked_in_at: Mapped[datetime | None] = mapped_column(default=None)
    checkin_method: Mapped[str | None] = mapped_column(String(10), default=None)
    late: Mapped[bool] = mapped_column(default=False)
    rebooked_from: Mapped[str | None] = mapped_column(String(40), default=None)
    cancel_reason: Mapped[str | None] = mapped_column(String(24), default=None)
    call_flag: Mapped[bool] = mapped_column(default=False)  # "call the applicant" in the list
    via_waitlist: Mapped[bool] = mapped_column(default=False)
    proposed_slot_id: Mapped[str | None] = mapped_column(String(40), default=None)  # branch "move"
    booked_at: Mapped[datetime | None] = mapped_column(default=None)
    no_show_at: Mapped[datetime | None] = mapped_column(default=None)


class WaitlistEntry(Base, TenantMixin, TimestampMixin):
    __tablename__ = "waitlist_entries"
    __table_args__ = (
        UniqueConstraint("application_id", "branch_id", "kind", name="uq_waitlist_entry"),
        Index("ix_waitlist_order", "branch_id", "kind", "position"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    branch_id: Mapped[str] = mapped_column(String(40))
    kind: Mapped[str] = mapped_column(String(20), default="group_interview")
    application_id: Mapped[str] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"))
    position: Mapped[int] = mapped_column(
        BigInteger, WAITLIST_POSITION, server_default=WAITLIST_POSITION.next_value()
    )
    status: Mapped[str] = mapped_column(String(10), default="waiting")
    offered_booking_id: Mapped[str | None] = mapped_column(String(40), default=None)
    offer_expires_at: Mapped[datetime | None] = mapped_column(default=None)
    unanswered_offers: Mapped[int] = mapped_column(default=0)
    left_reason: Mapped[str | None] = mapped_column(String(40), default=None)
    # slots this person passed on or let expire: the seat goes to the next in line, not back
    declined_slot_ids: Mapped[list[str]] = jsonb_list()


class ScheduledMessage(Base, TenantMixin, TimestampMixin):
    """Durable reminder queue with a deterministic idempotency key per booking and kind."""

    __tablename__ = "scheduled_messages"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_scheduled_messages_key"),
        Index("ix_scheduled_messages_due", "status", "due_at"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    kind: Mapped[str] = mapped_column(String(20))
    application_id: Mapped[str] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), index=True
    )
    ref_id: Mapped[str | None] = mapped_column(String(40), default=None)  # booking, offer, …
    due_at: Mapped[datetime]
    deadline: Mapped[datetime]
    status: Mapped[str] = mapped_column(String(16), default="pending")
    idempotency_key: Mapped[str] = mapped_column(String(120))
    sent_at: Mapped[datetime | None] = mapped_column(default=None)
    attempts: Mapped[int] = mapped_column(default=0)
    data: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
