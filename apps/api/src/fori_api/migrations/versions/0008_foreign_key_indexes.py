"""Indexes for the foreign keys that lists filter by and deletions follow.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-24
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

INDEXES = (
    ("branches", "region_id"),
    ("replacements", "opening_id"),
    ("inbox_threads", "application_id"),
    ("scheduled_messages", "application_id"),
)


def upgrade() -> None:
    for table, column in INDEXES:
        op.create_index(f"ix_{table}_{column}", table, [column])


def downgrade() -> None:
    for table, column in reversed(INDEXES):
        op.drop_index(f"ix_{table}_{column}", table_name=table)
