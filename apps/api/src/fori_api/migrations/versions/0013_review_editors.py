"""Keep the identities of requisition editors private across publication reviews."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "requisitions",
        sa.Column("review_editors", JSONB(), nullable=False, server_default="[]"),
    )


def downgrade() -> None:
    if (
        op.get_bind()
        .execute(
            sa.text(
                "SELECT 1 FROM requisitions WHERE jsonb_array_length(review_editors) > 0 LIMIT 1"
            )
        )
        .first()
    ):
        raise RuntimeError("Preserve editor history before downgrading publication review")
    op.drop_column("requisitions", "review_editors")
