"""Whether Fori is installed for each organisation in Resana (Core's org_products).

``org_installs`` is a system table without a tenant: Core announces installs and uninstalls
(``core.product.installed``/``uninstalled``) and the scheduled loops, public pages and the console
read it. ``publications.suspended_from`` keeps the status a channel had when Fori was uninstalled,
so a reinstall resumes it exactly.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "org_installs",
        sa.Column("org_id", sa.String(40), primary_key=True),
        sa.Column("installed", sa.Boolean(), nullable=False),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source", sa.String(20), nullable=True),
        sa.Column(
            "recorded_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.add_column("publications", sa.Column("suspended_from", sa.String(16), nullable=True))


def downgrade() -> None:
    op.drop_column("publications", "suspended_from")
    op.drop_table("org_installs")
