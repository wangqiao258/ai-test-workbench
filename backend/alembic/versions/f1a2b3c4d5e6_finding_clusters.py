"""add finding clusters

Revision ID: f1a2b3c4d5e6
Revises: e9f0a1b2c3d4
Create Date: 2026-11-30
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "f1a2b3c4d5e6"
down_revision = "e9f0a1b2c3d4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("finding", sa.Column("cluster_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column(
        "finding",
        sa.Column(
            "is_cluster_root",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
    )
    op.add_column(
        "finding",
        sa.Column("related_finding_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.execute(sa.text("UPDATE finding SET cluster_id = id WHERE cluster_id IS NULL"))
    op.alter_column("finding", "cluster_id", nullable=False)
    op.create_index("ix_finding_cluster_id", "finding", ["cluster_id"])
    op.create_index("ix_finding_related_finding_id", "finding", ["related_finding_id"])
    op.create_foreign_key(
        "fk_finding_related_finding_id",
        "finding",
        "finding",
        ["related_finding_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint("fk_finding_related_finding_id", "finding", type_="foreignkey")
    op.drop_index("ix_finding_related_finding_id", table_name="finding")
    op.drop_index("ix_finding_cluster_id", table_name="finding")
    op.drop_column("finding", "related_finding_id")
    op.drop_column("finding", "is_cluster_root")
    op.drop_column("finding", "cluster_id")
