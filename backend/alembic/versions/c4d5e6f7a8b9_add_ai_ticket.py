"""add ai ticket

Revision ID: c4d5e6f7a8b9
Revises: b3c4d5e6f7a8
Create Date: 2026-12-02 17:05:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c4d5e6f7a8b9"
down_revision: str | None = "b3c4d5e6f7a8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "ai_ticket",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("project_id", sa.UUID(), nullable=False),
        sa.Column("resource", sa.String(length=200), nullable=False),
        sa.Column("run_ref", sa.String(length=120), nullable=True),
        sa.Column("nodeid", sa.Text(), nullable=True),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("token_ciphertext", sa.Text(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["project.id"],
            name=op.f("fk_ai_ticket_project_id_project"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ai_ticket")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_ai_ticket_token_hash")),
    )
    op.create_index(op.f("ix_ai_ticket_project_id"), "ai_ticket", ["project_id"], unique=False)
    op.create_index(op.f("ix_ai_ticket_expires_at"), "ai_ticket", ["expires_at"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_ai_ticket_expires_at"), table_name="ai_ticket")
    op.drop_index(op.f("ix_ai_ticket_project_id"), table_name="ai_ticket")
    op.drop_table("ai_ticket")
