"""Replacement search: a seat that is free again after a lost offer or a person who did not start,
and the people asked to take it.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-23
"""

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from fori_api.migrations.rls import disable_rls, enable_rls

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _now(name: str) -> sa.Column[Any]:
    return sa.Column(
        name, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def _times() -> list[sa.Column[Any]]:
    return [
        sa.Column("tenant_id", sa.String(40), nullable=False),
        _now("created_at"),
        _now("updated_at"),
    ]


def upgrade() -> None:
    op.create_table(
        "replacements",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column(
            "opening_id",
            sa.String(40),
            sa.ForeignKey("openings.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("branch_id", sa.String(40), nullable=False),
        sa.Column("offer_id", sa.String(40), sa.ForeignKey("offers.id", ondelete="SET NULL")),
        sa.Column("reason", sa.String(10), nullable=False),
        sa.Column("shift_key", sa.String(32), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("seat_free", sa.Boolean(), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("created_by", sa.String(64)),
        sa.Column("taken_by", sa.String(40)),
        sa.Column("new_offer_id", sa.String(40)),
        sa.Column("closed_at", sa.DateTime(timezone=True)),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        *_times(),
    )
    op.create_index("ix_replacements_tenant_id", "replacements", ["tenant_id"])
    op.create_index("ix_replacements_branch_id", "replacements", ["branch_id"])
    op.create_index("ix_replacements_status", "replacements", ["tenant_id", "status"])
    op.create_index(
        "uq_replacements_offer",
        "replacements",
        ["offer_id"],
        unique=True,
        postgresql_where=sa.text("offer_id IS NOT NULL"),
    )
    op.create_table(
        "replacement_invites",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column(
            "replacement_id",
            sa.String(40),
            sa.ForeignKey("replacements.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "application_id",
            sa.String(40),
            sa.ForeignKey("applications.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "facts",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="{}",
            nullable=False,
        ),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("invited_by", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("answered_at", sa.DateTime(timezone=True)),
        *_times(),
    )
    op.create_index("ix_replacement_invites_tenant_id", "replacement_invites", ["tenant_id"])
    op.create_index(
        "ix_replacement_invites_application_id", "replacement_invites", ["application_id"]
    )
    op.create_index(
        "uq_replacement_invites",
        "replacement_invites",
        ["replacement_id", "application_id"],
        unique=True,
    )
    enable_rls("replacements")
    enable_rls("replacement_invites")


def downgrade() -> None:
    for table in ("replacement_invites", "replacements"):
        disable_rls(table)
        op.drop_table(table)
