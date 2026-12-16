"""What agents ask Fori to do through MCP (README "AI and agents", ADR 0019).

- ``AgentAction``: an ``outward`` or ``critical`` tool call waiting for a person. Nothing happens
  until a person approves it in fori-manager (or through ``/v1/agent-actions``); Fori then runs it
  with the approver's own permissions and keeps the outcome.
- ``McpToolCall``: the stored answer of an effectful tool call, keyed by the caller's
  ``idempotency_key``, so a retried call never acts twice.
- ``VoiceScreening``: a voice screening Fori asked Resana's realtime layer to run; the answers
  arrive later as an event and only feed the explainable rules.
"""

from datetime import datetime
from typing import Any

from sqlalchemy import ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from fori_api.db import Base, TenantMixin, TimestampMixin
from fori_api.models.org import jsonb_dict, jsonb_list


class AgentAction(Base, TenantMixin, TimestampMixin):
    __tablename__ = "agent_actions"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)  # aga_…
    tool: Mapped[str] = mapped_column(String(60))
    authority: Mapped[str] = mapped_column(String(10))  # outward | critical
    # pending → approved → executed | failed; pending → rejected | expired
    status: Mapped[str] = mapped_column(String(10), default="pending")
    arguments: Mapped[dict[str, Any]] = jsonb_dict()  # the validated tool input (ids, no PII)
    summary: Mapped[dict[str, Any]] = jsonb_dict()  # what the reviewer sees: counts and titles
    # Snapshot the local requirement at creation. A deployment change must not release
    # an in-progress request. Only the first reviewer is kept here, never an OTP.
    approvals_required: Mapped[int] = mapped_column(default=1, server_default="1")
    first_reviewer: Mapped[str | None] = mapped_column(String(64), default=None)
    review_fingerprint: Mapped[str | None] = mapped_column(String(64), default=None)
    requested_by: Mapped[str] = mapped_column(String(64))  # the person the agent works for
    requested_by_type: Mapped[str] = mapped_column(String(8))  # agent | user | service
    agent: Mapped[str | None] = mapped_column(String(80), default=None)
    run_id: Mapped[str | None] = mapped_column(String(120), default=None)
    client_id: Mapped[str | None] = mapped_column(String(80), default=None)
    expires_at: Mapped[datetime]
    decided_by: Mapped[str | None] = mapped_column(String(64), default=None)
    decided_at: Mapped[datetime | None] = mapped_column(default=None)
    decision_note: Mapped[str | None] = mapped_column(Text, default=None)
    result: Mapped[dict[str, Any]] = jsonb_dict()
    error: Mapped[dict[str, Any]] = jsonb_dict()

    __table_args__ = (Index("ix_agent_actions_status", "tenant_id", "status", "created_at"),)


class McpToolCall(Base, TenantMixin, TimestampMixin):
    __tablename__ = "mcp_tool_calls"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)  # mtc_…
    tool: Mapped[str] = mapped_column(String(60))
    subject: Mapped[str] = mapped_column(String(64))
    agent: Mapped[str | None] = mapped_column(String(80), default=None)
    run_id: Mapped[str | None] = mapped_column(String(120), default=None)
    idempotency_key: Mapped[str] = mapped_column(String(255))
    fingerprint: Mapped[str] = mapped_column(String(64))  # sha256 of the canonical arguments
    result: Mapped[dict[str, Any]] = jsonb_dict()

    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "subject", "tool", "idempotency_key", name="uq_mcp_tool_calls_key"
        ),
    )


class VoiceScreening(Base, TenantMixin, TimestampMixin):
    __tablename__ = "voice_screenings"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)  # vsc_…
    application_id: Mapped[str] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), index=True
    )
    # requested → completed | failed | unanswered
    status: Mapped[str] = mapped_column(String(12), default="requested")
    language: Mapped[str] = mapped_column(String(5), default="fa")
    question_ids: Mapped[list[str]] = jsonb_list()
    requested_by: Mapped[str] = mapped_column(String(64))
    agent_action_id: Mapped[str | None] = mapped_column(String(40), default=None)
    answers: Mapped[dict[str, Any]] = jsonb_dict()  # question id → normalised answer
    transcript_file_id: Mapped[str | None] = mapped_column(String(64), default=None)
    completed_at: Mapped[datetime | None] = mapped_column(default=None)
