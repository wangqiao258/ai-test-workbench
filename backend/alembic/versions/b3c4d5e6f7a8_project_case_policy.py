"""add project case policy

Revision ID: b3c4d5e6f7a8
Revises: a2b3c4d5e6f7
Create Date: 2026-11-30
"""

from alembic import op
import sqlalchemy as sa

revision = "b3c4d5e6f7a8"
down_revision = "a2b3c4d5e6f7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "project",
        sa.Column(
            "case_policy",
            sa.String(length=16),
            nullable=False,
            server_default="advisory",
        ),
    )


def downgrade() -> None:
    op.drop_column("project", "case_policy")
