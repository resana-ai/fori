"""Inbox threads, "my tasks", saved views, exports, offline sync receipts, the funnel facts and
usage records (spec §3, §5)."""

from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from fori_api.db import Base, TenantMixin, TimestampMixin, utcnow
from fori_api.models.org import jsonb_dict, jsonb_list


class InboxThread(Base, TenantMixin, TimestampMixin):
    __tablename__ = "inbox_threads"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    branch_id: Mapped[str] = mapped_column(String(40), index=True)
    application_id: Mapped[str] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), index=True
    )
    channel: Mapped[str] = mapped_column(String(10))  # web | bale | telegram | sms
    status: Mapped[str] = mapped_column(String(10), default="open")
    assignee_id: Mapped[str | None] = mapped_column(String(64), default=None)
    core_conversation_id: Mapped[str | None] = mapped_column(String(64), default=None)
    sla_due_at: Mapped[datetime]
    last_message_at: Mapped[datetime] = mapped_column(default=utcnow)
    escalated_at: Mapped[datetime | None] = mapped_column(default=None)


class InboxMessage(Base, TenantMixin, TimestampMixin):
    __tablename__ = "inbox_messages"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    thread_id: Mapped[str] = mapped_column(
        ForeignKey("inbox_threads.id", ondelete="CASCADE"), index=True
    )
    direction: Mapped[str] = mapped_column(String(3))  # in | out
    author_id: Mapped[str | None] = mapped_column(String(64), default=None)
    body: Mapped[str] = mapped_column(Text)
    from_voice: Mapped[bool] = mapped_column(default=False)


class Task(Base, TenantMixin, TimestampMixin):
    __tablename__ = "tasks"
    __table_args__ = (Index("ix_tasks_assignee", "assignee_id", "status", "due_at"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    branch_id: Mapped[str | None] = mapped_column(String(40), default=None, index=True)
    kind: Mapped[str] = mapped_column(String(20))
    ref: Mapped[str] = mapped_column(String(80))
    title: Mapped[str] = mapped_column(String(200))
    assignee_id: Mapped[str | None] = mapped_column(String(64), default=None)  # None = HQ queue
    due_at: Mapped[datetime]
    status: Mapped[str] = mapped_column(String(10), default="open")
    snoozed_until: Mapped[datetime | None] = mapped_column(default=None)
    completed_by: Mapped[str | None] = mapped_column(String(64), default=None)
    completed_at: Mapped[datetime | None] = mapped_column(default=None)
    data: Mapped[dict[str, Any]] = jsonb_dict()


class SavedView(Base, TenantMixin, TimestampMixin):
    __tablename__ = "saved_views"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(64), index=True)
    scope: Mapped[str] = mapped_column(String(8), default="private")  # private | org
    resource: Mapped[str] = mapped_column(String(16))  # applications | reports
    name: Mapped[str] = mapped_column(String(120))
    filters: Mapped[dict[str, Any]] = jsonb_dict()
    columns: Mapped[list[str]] = jsonb_list()


class ExportJob(Base, TenantMixin, TimestampMixin):
    __tablename__ = "export_jobs"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    kind: Mapped[str] = mapped_column(String(20))
    filters: Mapped[dict[str, Any]] = jsonb_dict()
    format: Mapped[str] = mapped_column(String(5))  # csv | xlsx
    contains_pii: Mapped[bool] = mapped_column(default=False)
    status: Mapped[str] = mapped_column(String(10), default="queued")
    file_id: Mapped[str | None] = mapped_column(String(40), default=None)
    row_count: Mapped[int] = mapped_column(default=0)
    requested_by: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime]
    error: Mapped[str | None] = mapped_column(String(200), default=None)


class OfflineOp(Base, TenantMixin, TimestampMixin):
    __tablename__ = "offline_ops"
    __table_args__ = (UniqueConstraint("tenant_id", "idempotency_key", name="uq_offline_ops_key"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    idempotency_key: Mapped[str] = mapped_column(String(80))
    device_id: Mapped[str] = mapped_column(String(64))
    user_id: Mapped[str] = mapped_column(String(64))
    op: Mapped[str] = mapped_column(String(12))  # check_in | decision | note
    client_at: Mapped[datetime]
    result: Mapped[str] = mapped_column(String(10))  # applied | duplicate | conflict
    detail: Mapped[dict[str, Any]] = jsonb_dict()


class FunnelEvent(Base, TenantMixin):
    """One anonymous funnel fact (view, apply start, step …) — the ``fori-int.funnel`` stream."""

    __tablename__ = "funnel_events"
    __table_args__ = (Index("ix_funnel_events_at", "tenant_id", "kind", "at"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String(16))
    requisition_id: Mapped[str | None] = mapped_column(String(40), default=None)
    opening_id: Mapped[str | None] = mapped_column(String(40), default=None)
    branch_id: Mapped[str | None] = mapped_column(String(40), default=None)
    publication_id: Mapped[str | None] = mapped_column(String(40), default=None)
    channel: Mapped[str | None] = mapped_column(String(16), default=None)
    step: Mapped[str | None] = mapped_column(String(30), default=None)
    at: Mapped[datetime] = mapped_column(default=utcnow)


class UsageRecord(Base, TenantMixin, TimestampMixin):
    __tablename__ = "usage_records"
    __table_args__ = (
        UniqueConstraint("tenant_id", "metric", "period", "subject", name="uq_usage_records"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    metric: Mapped[str] = mapped_column(String(20))  # active_branch | sms
    period: Mapped[str] = mapped_column(String(7))  # Jalali month, 1405-11
    subject: Mapped[str] = mapped_column(String(40), default="")  # branch id for active_branch
    quantity: Mapped[int] = mapped_column(default=1)
    reported: Mapped[bool] = mapped_column(default=False)


class RateCounter(Base):
    """Fixed-window counters for rate limits when Valkey is not configured (system table)."""

    __tablename__ = "rate_counters"

    key: Mapped[str] = mapped_column(String(160), primary_key=True)
    window_start: Mapped[datetime] = mapped_column(primary_key=True)
    count: Mapped[int] = mapped_column(default=0)
    data: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
