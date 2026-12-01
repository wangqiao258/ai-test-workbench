"""add case fingerprints

Revision ID: a2b3c4d5e6f7
Revises: f1a2b3c4d5e6
Create Date: 2026-11-30
"""

from alembic import op
import sqlalchemy as sa

revision = "a2b3c4d5e6f7"
down_revision = "f1a2b3c4d5e6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("test_case", sa.Column("fingerprint", sa.String(length=64), nullable=True))
    op.add_column("run_case", sa.Column("fingerprint", sa.String(length=64), nullable=True))
    op.create_index("ix_test_case_fingerprint", "test_case", ["fingerprint"])
    op.create_index("ix_run_case_fingerprint", "run_case", ["fingerprint"])


def downgrade() -> None:
    op.drop_index("ix_run_case_fingerprint", table_name="run_case")
    op.drop_index("ix_test_case_fingerprint", table_name="test_case")
    op.drop_column("run_case", "fingerprint")
    op.drop_column("test_case", "fingerprint")
