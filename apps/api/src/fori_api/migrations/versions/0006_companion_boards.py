"""Board ads posted by the browser companion: the board's manage and applicants links on each
publication, and when its applicants were last read.

The old default channel ``guided_manual`` (post by hand on Divar and the boards) becomes
``board:divar``, posted by the company's paired browser, in each organisation's default channels
and in requisitions that are not closed. Publications that already exist keep their mode.

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD, NEW = "guided_manual", "board:divar"


def _replaced(column: str) -> str:
    """``column`` (a JSON array of channel names) with OLD swapped for NEW, once, in order."""
    return (
        "(SELECT COALESCE(jsonb_agg(c ORDER BY n), '[]'::jsonb) FROM ("
        " SELECT DISTINCT ON (c) c, n FROM ("
        f"  SELECT CASE WHEN e = '{OLD}' THEN '{NEW}' ELSE e END AS c, n"
        f"  FROM jsonb_array_elements_text({column}) WITH ORDINALITY AS t(e, n)"
        " ) swapped ORDER BY c, n"
        ") kept)"
    )


def upgrade() -> None:
    op.add_column(
        "publications",
        sa.Column(
            "links",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="{}",
            nullable=False,
        ),
    )
    op.add_column(
        "publications", sa.Column("synced_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.execute("SELECT set_config('app.bypass_rls', 'on', true)")
    defaults = "value->'default_channels'"
    op.execute(
        f"UPDATE settings SET value = jsonb_set(value, '{{default_channels}}', {_replaced(defaults)}) "
        f"WHERE key = 'apply' AND jsonb_typeof({defaults}) = 'array' AND {defaults} ? '{OLD}'"
    )
    op.execute(
        f"UPDATE requisitions SET channels = {_replaced('channels')} "
        f"WHERE status <> 'closed' AND channels ? '{OLD}'"
    )


def downgrade() -> None:
    op.drop_column("publications", "synced_at")
    op.drop_column("publications", "links")
