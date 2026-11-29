"""normalize defect event status

Revision ID: c7d8e9f0a1b2
Revises: b9d0e1f2a3c4
Create Date: 2026-11-29 12:45:00.000000

"""
from collections.abc import Sequence

from alembic import op


revision: str = "c7d8e9f0a1b2"
down_revision: str | None = "b9d0e1f2a3c4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

LEGACY_STATUSES = "'new', 'confirmed', 'fixing', 'fixed'"


def upgrade() -> None:
    op.execute(
        f"UPDATE defect_event SET to_status = 'open' "
        f"WHERE to_status IN ({LEGACY_STATUSES})"
    )
    op.execute(
        f"UPDATE defect_event SET from_status = 'open' "
        f"WHERE from_status IN ({LEGACY_STATUSES})"
    )


def downgrade() -> None:
    op.execute("UPDATE defect_event SET to_status = 'new' WHERE to_status = 'open'")
    op.execute("UPDATE defect_event SET from_status = 'new' WHERE from_status = 'open'")
