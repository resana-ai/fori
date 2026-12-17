"""Snapshot optional product-local dual review on each agent action."""

import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("agent_actions", sa.Column("approvals_required", sa.Integer(), nullable=False, server_default="1"))
    op.add_column("agent_actions", sa.Column("first_reviewer", sa.String(64), nullable=True))
    op.add_column("agent_actions", sa.Column("review_fingerprint", sa.String(64), nullable=True))
    op.create_check_constraint(
        "ck_agent_local_review", "agent_actions",
        "approvals_required IN (1, 2) AND ((first_reviewer IS NULL AND review_fingerprint IS NULL) OR "
        "(approvals_required = 2 AND first_reviewer IS NOT NULL AND review_fingerprint IS NOT NULL))",
    )


def downgrade() -> None:
    active = op.get_bind().execute(sa.text(
        "SELECT 1 FROM agent_actions WHERE approvals_required=2 AND status IN ('pending','approved') LIMIT 1"
    )).first()
    if active is not None:
        raise RuntimeError("Resolve or expire outstanding dual review requests before downgrade")
    op.drop_constraint("ck_agent_local_review", "agent_actions", type_="check")
    op.drop_column("agent_actions", "review_fingerprint")
    op.drop_column("agent_actions", "first_reviewer")
    op.drop_column("agent_actions", "approvals_required")
