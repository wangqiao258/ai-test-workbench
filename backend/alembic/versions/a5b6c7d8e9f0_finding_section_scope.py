"""add finding requirement section and scope

Revision ID: a5b6c7d8e9f0
Revises: f4a5b6c7d8e9
Create Date: 2026-12-05
"""

from alembic import op
import sqlalchemy as sa

revision = "a5b6c7d8e9f0"
down_revision = "f4a5b6c7d8e9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "finding",
        sa.Column("requirement_section_key", sa.String(length=32), nullable=False, server_default=""),
    )
    op.add_column(
        "finding",
        sa.Column("scope", sa.String(length=16), nullable=False, server_default=""),
    )
    op.execute(
        """
        UPDATE finding f SET scope = tc.scope
        FROM test_case tc
        WHERE tc.project_id = f.project_id AND tc.nodeid = f.nodeid
        """
    )
    op.execute(
        """
        UPDATE finding f SET requirement_section_key = COALESCE((
          SELECT m.section_key
          FROM case_requirement_marker m
          JOIN test_case tc ON tc.id = m.case_id
          WHERE tc.project_id = f.project_id
            AND tc.nodeid = f.nodeid
            AND m.requirement_external_id = f.requirement_external_id
            AND m.section_key <> ''
          ORDER BY m.section_key
          LIMIT 1
        ), '')
        WHERE f.requirement_external_id IS NOT NULL
        """
    )


def downgrade() -> None:
    op.drop_column("finding", "scope")
    op.drop_column("finding", "requirement_section_key")
