"""add bug contract report snapshot

Revision ID: a8b9c0d1e2f3
Revises: e6f7a8b9c0d1
Create Date: 2026-12-06
"""

from alembic import op
import sqlalchemy as sa

revision = "a8b9c0d1e2f3"
down_revision = "e6f7a8b9c0d1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "finding",
        sa.Column("report", sa.JSON(), nullable=False, server_default=sa.text("'{}'::json")),
    )
    op.execute(
        "UPDATE finding SET expected_source = 'legacy'"
        " WHERE expected_source IS DISTINCT FROM 'legacy'"
    )
    op.execute(
        "UPDATE finding SET report = '{\"version\": \"legacy\"}'::json"
        " WHERE report::text = '{}'"
    )


def downgrade() -> None:
    op.drop_column("finding", "report")
