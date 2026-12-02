"""add case marker query indexes

Revision ID: a1b2c3d4e5f7
Revises: d9e0f1a2b3c4
Create Date: 2026-12-02 22:40:00.000000
"""
from collections.abc import Sequence

from alembic import op

revision: str = "a1b2c3d4e5f7"
down_revision: str | None = "d9e0f1a2b3c4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index(
        "ix_case_requirement_marker_project_req",
        "case_requirement_marker",
        ["project_id", "requirement_external_id"],
    )
    op.create_index(
        "ix_case_operation_marker_project_op",
        "case_operation_marker",
        ["project_id", "operation_external_id"],
    )
    op.create_index(
        "ix_test_case_project_file_nodeid",
        "test_case",
        ["project_id", "file", "nodeid"],
    )


def downgrade() -> None:
    op.drop_index("ix_test_case_project_file_nodeid", table_name="test_case")
    op.drop_index(
        "ix_case_operation_marker_project_op", table_name="case_operation_marker"
    )
    op.drop_index(
        "ix_case_requirement_marker_project_req", table_name="case_requirement_marker"
    )
