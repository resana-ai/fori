"""Agents through MCP: actions waiting for a person, idempotent tool calls, voice screenings, and
the stored answers of ``Idempotency-Key`` requests (PostgreSQL when Valkey is not configured).

``agent_actions``, ``mcp_tool_calls`` and ``voice_screenings`` are tenant tables with row-level
security; ``idempotency_records`` is keyed by a hash of the caller and has no tenant.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from fori_api.migrations.rls import disable_rls, enable_rls

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TENANT_TABLES = ("agent_actions", "mcp_tool_calls", "voice_screenings")


def _jsonb(name: str, default: str = "{}") -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        name, postgresql.JSONB(astext_type=sa.Text()), server_default=default, nullable=False
    )


def _timestamps() -> list[sa.Column]:  # type: ignore[type-arg]
    return [
        sa.Column("tenant_id", sa.String(40), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    ]


def upgrade() -> None:
    op.create_table(
        "agent_actions",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("tool", sa.String(60), nullable=False),
        sa.Column("authority", sa.String(10), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        _jsonb("arguments"),
        _jsonb("summary"),
        sa.Column("requested_by", sa.String(64), nullable=False),
        sa.Column("requested_by_type", sa.String(8), nullable=False),
        sa.Column("agent", sa.String(80), nullable=True),
        sa.Column("run_id", sa.String(120), nullable=True),
        sa.Column("client_id", sa.String(80), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decided_by", sa.String(64), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decision_note", sa.Text(), nullable=True),
        _jsonb("result"),
        _jsonb("error"),
        *_timestamps(),
    )
    op.create_index("ix_agent_actions_tenant_id", "agent_actions", ["tenant_id"])
    op.create_index(
        "ix_agent_actions_status", "agent_actions", ["tenant_id", "status", "created_at"]
    )
    op.create_table(
        "mcp_tool_calls",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("tool", sa.String(60), nullable=False),
        sa.Column("subject", sa.String(64), nullable=False),
        sa.Column("agent", sa.String(80), nullable=True),
        sa.Column("run_id", sa.String(120), nullable=True),
        sa.Column("idempotency_key", sa.String(255), nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        _jsonb("result"),
        *_timestamps(),
        sa.UniqueConstraint(
            "tenant_id", "subject", "tool", "idempotency_key", name="uq_mcp_tool_calls_key"
        ),
    )
    op.create_index("ix_mcp_tool_calls_tenant_id", "mcp_tool_calls", ["tenant_id"])
    op.create_table(
        "voice_screenings",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column(
            "application_id",
            sa.String(40),
            sa.ForeignKey("applications.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("language", sa.String(5), nullable=False),
        _jsonb("question_ids", "[]"),
        sa.Column("requested_by", sa.String(64), nullable=False),
        sa.Column("agent_action_id", sa.String(40), nullable=True),
        _jsonb("answers"),
        sa.Column("transcript_file_id", sa.String(64), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        *_timestamps(),
    )
    op.create_index("ix_voice_screenings_tenant_id", "voice_screenings", ["tenant_id"])
    op.create_index(
        "ix_voice_screenings_application_id", "voice_screenings", ["application_id"]
    )
    op.create_table(
        "idempotency_records",
        sa.Column("key", sa.String(300), primary_key=True),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        _jsonb("record"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_idempotency_records_expires_at", "idempotency_records", ["expires_at"])
    for table in TENANT_TABLES:
        enable_rls(table)


def downgrade() -> None:
    for table in TENANT_TABLES:
        disable_rls(table)
    op.drop_index("ix_idempotency_records_expires_at", table_name="idempotency_records")
    op.drop_table("idempotency_records")
    op.drop_index("ix_voice_screenings_application_id", table_name="voice_screenings")
    op.drop_index("ix_voice_screenings_tenant_id", table_name="voice_screenings")
    op.drop_table("voice_screenings")
    op.drop_index("ix_mcp_tool_calls_tenant_id", table_name="mcp_tool_calls")
    op.drop_table("mcp_tool_calls")
    op.drop_index("ix_agent_actions_status", table_name="agent_actions")
    op.drop_index("ix_agent_actions_tenant_id", table_name="agent_actions")
    op.drop_table("agent_actions")
