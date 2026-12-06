"""add test case scope

Revision ID: f4a5b6c7d8e9
Revises: e3f4a5b6c7d8
Create Date: 2026-12-05
"""

from alembic import op
import sqlalchemy as sa

revision = "f4a5b6c7d8e9"
down_revision = "e3f4a5b6c7d8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "test_case",
        sa.Column("scope", sa.String(length=16), nullable=False, server_default=""),
    )
    op.execute(
        """
        UPDATE test_case SET scope = CASE
          WHEN tags::text LIKE '%"security"%' OR tags::text LIKE '%"authz"%' THEN 'risk'
          WHEN EXISTS (
            SELECT 1 FROM case_requirement_marker m
            WHERE m.case_id = test_case.id AND m.section_key <> ''
          ) THEN 'section'
          WHEN EXISTS (
            SELECT 1 FROM case_requirement_marker m
            WHERE m.case_id = test_case.id
          ) THEN 'document'
          ELSE 'exploratory' END
        """
    )


def downgrade() -> None:
    op.drop_column("test_case", "scope")
