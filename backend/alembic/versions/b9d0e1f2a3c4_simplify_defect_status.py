"""simplify defect status

Revision ID: b9d0e1f2a3c4
Revises: a7b8c9d0e1f2
Create Date: 2026-11-29 12:10:00.000000

"""
from collections.abc import Sequence

from alembic import op


revision: str = "b9d0e1f2a3c4"
down_revision: str | None = "a7b8c9d0e1f2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("UPDATE defect SET status = 'open' WHERE status <> 'closed'")


def downgrade() -> None:
    op.execute("UPDATE defect SET status = 'new' WHERE status = 'open'")
