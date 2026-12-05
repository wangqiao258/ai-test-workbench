"""add scenario cell markers and work tickets

Revision ID: d5e6f7a8b9c0
Revises: b6c7d8e9f0a1
Create Date: 2026-12-06
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "d5e6f7a8b9c0"
down_revision = "b6c7d8e9f0a1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "case_scenario_marker",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("project_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("project.id", ondelete="CASCADE"), nullable=False),
        sa.Column("case_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("test_case.id", ondelete="CASCADE"), nullable=False),
        sa.Column("scenario_key", sa.String(length=32), nullable=False),
        sa.Column("method", sa.String(length=16), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False, server_default="declared"),
        sa.Column("confidence", sa.Integer(), nullable=False, server_default="100"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("case_id", "scenario_key", "method",
                            name="uq_case_scenario_marker_case_cell"),
    )
    op.create_index("ix_case_scenario_marker_project_id", "case_scenario_marker", ["project_id"])
    op.create_index("ix_case_scenario_marker_case_id", "case_scenario_marker", ["case_id"])

    op.create_table(
        "work_ticket",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("project_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("project.id", ondelete="CASCADE"), nullable=False),
        sa.Column("ticket_no", sa.String(length=32), nullable=False),
        sa.Column("kind", sa.String(length=24), nullable=False, server_default="author_cell"),
        sa.Column("requirement_external_id", sa.String(length=128), nullable=False),
        sa.Column("section_key", sa.String(length=32), nullable=False),
        sa.Column("section_hash", sa.String(length=32), nullable=False, server_default=""),
        sa.Column("section_title", sa.String(length=255), nullable=False, server_default=""),
        sa.Column("scenario_key", sa.String(length=32), nullable=False),
        sa.Column("method", sa.String(length=16), nullable=False),
        sa.Column("scenario", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="open"),
        sa.Column("quota", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("min_cases", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("max_cases", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("run_scope", sa.JSON(), nullable=False),
        sa.Column("acceptance", sa.JSON(), nullable=False),
        sa.Column("claimed_by_token_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("lease_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("run_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("run.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("ticket_no", name="uq_work_ticket_ticket_no"),
    )
    op.create_index("ix_work_ticket_project_status", "work_ticket", ["project_id", "status"])
    op.create_index("ix_work_ticket_claimed_by_token_id", "work_ticket", ["claimed_by_token_id"])


def downgrade() -> None:
    op.drop_table("work_ticket")
    op.drop_table("case_scenario_marker")
