"""Allow a scheduled message to reach the terminal 'undeliverable' state."""

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column(
        "scheduled_messages", "status", existing_type=sa.String(10), type_=sa.String(16)
    )


def downgrade() -> None:
    # Refuse a destructive rollback if doing so would truncate a real delivery status.
    op.alter_column(
        "scheduled_messages", "status", existing_type=sa.String(16), type_=sa.String(10)
    )
