"""rename defect source to review

Revision ID: a7b8c9d0e1f2
Revises: ce60c88a9d85
Create Date: 2026-11-29 11:30:00.000000

"""
from collections.abc import Sequence

from alembic import op


revision: str = "a7b8c9d0e1f2"
down_revision: str | None = "ce60c88a9d85"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("UPDATE defect SET source = 'AI 评审' WHERE source = 'AI 审判'")


def downgrade() -> None:
    op.execute("UPDATE defect SET source = 'AI 审判' WHERE source = 'AI 评审'")
