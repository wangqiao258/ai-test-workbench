"""add finding scenario cell attribution

Revision ID: e6f7a8b9c0d1
Revises: d5e6f7a8b9c0
Create Date: 2026-12-06
"""

from alembic import op
import sqlalchemy as sa

revision = "e6f7a8b9c0d1"
down_revision = "d5e6f7a8b9c0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("finding", sa.Column(
        "scenario_key", sa.String(length=32), nullable=False, server_default=""))
    op.add_column("finding", sa.Column(
        "method", sa.String(length=16), nullable=False, server_default=""))
    op.add_column("finding", sa.Column(
        "expected_source", sa.String(length=16), nullable=False, server_default=""))


def downgrade() -> None:
    op.drop_column("finding", "expected_source")
    op.drop_column("finding", "method")
    op.drop_column("finding", "scenario_key")
