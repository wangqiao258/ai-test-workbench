"""add finding expected and actual results

Revision ID: d9e0f1a2b3c4
Revises: c4d5e6f7a8b9
Create Date: 2026-12-02 20:00:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d9e0f1a2b3c4"
down_revision: str | None = "c4d5e6f7a8b9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "finding",
        sa.Column("expected", sa.Text(), nullable=False, server_default=""),
    )
    op.add_column(
        "finding",
        sa.Column("actual", sa.Text(), nullable=False, server_default=""),
    )


def downgrade() -> None:
    op.drop_column("finding", "actual")
    op.drop_column("finding", "expected")
