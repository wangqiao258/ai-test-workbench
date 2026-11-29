"""drop finding confidence

Revision ID: ce60c88a9d85
Revises: f2a3b4c5d6e7
Create Date: 2026-11-29 10:52:16.145930

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "ce60c88a9d85"
down_revision: str | None = "f2a3b4c5d6e7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_column("finding", "confidence")


def downgrade() -> None:
    op.add_column("finding", sa.Column("confidence", sa.Float(), nullable=True))
    op.execute("UPDATE finding SET confidence = 0 WHERE confidence IS NULL")
    op.alter_column("finding", "confidence", nullable=False)
