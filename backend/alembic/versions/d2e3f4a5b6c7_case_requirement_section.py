"""add case requirement section

Revision ID: d2e3f4a5b6c7
Revises: c1d2e3f4a5b6
Create Date: 2026-12-05
"""

from alembic import op
import sqlalchemy as sa

revision = "d2e3f4a5b6c7"
down_revision = "c1d2e3f4a5b6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "case_requirement_marker",
        sa.Column("section_key", sa.String(length=32), nullable=False, server_default=""),
    )
    op.add_column(
        "case_requirement_marker",
        sa.Column("section_title", sa.String(length=255), nullable=False, server_default=""),
    )
    op.add_column(
        "case_requirement_marker",
        sa.Column(
            "section_path",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'[]'::json"),
        ),
    )
    op.add_column("case_requirement_marker", sa.Column("line_start", sa.Integer(), nullable=True))
    op.add_column("case_requirement_marker", sa.Column("line_end", sa.Integer(), nullable=True))
    op.drop_constraint(
        "uq_case_requirement_marker_case_req",
        "case_requirement_marker",
        type_="unique",
    )
    op.create_unique_constraint(
        "uq_case_requirement_marker_case_req_section",
        "case_requirement_marker",
        ["case_id", "requirement_external_id", "section_key"],
    )
    op.create_index(
        "ix_case_requirement_marker_section",
        "case_requirement_marker",
        ["project_id", "requirement_external_id", "section_key"],
    )
    op.drop_column("operation", "requirement_external_ids")
    op.drop_column("requirement", "read_marks")


def downgrade() -> None:
    op.add_column(
        "requirement",
        sa.Column(
            "read_marks",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'[]'::json"),
        ),
    )
    op.add_column(
        "operation",
        sa.Column(
            "requirement_external_ids",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'[]'::json"),
        ),
    )
    op.drop_index(
        "ix_case_requirement_marker_section",
        table_name="case_requirement_marker",
    )
    op.drop_constraint(
        "uq_case_requirement_marker_case_req_section",
        "case_requirement_marker",
        type_="unique",
    )
    op.execute(
        """
        DELETE FROM case_requirement_marker a
        USING case_requirement_marker b
        WHERE a.case_id = b.case_id
          AND a.requirement_external_id = b.requirement_external_id
          AND a.id > b.id
        """
    )
    op.create_unique_constraint(
        "uq_case_requirement_marker_case_req",
        "case_requirement_marker",
        ["case_id", "requirement_external_id"],
    )
    op.drop_column("case_requirement_marker", "line_end")
    op.drop_column("case_requirement_marker", "line_start")
    op.drop_column("case_requirement_marker", "section_path")
    op.drop_column("case_requirement_marker", "section_title")
    op.drop_column("case_requirement_marker", "section_key")
