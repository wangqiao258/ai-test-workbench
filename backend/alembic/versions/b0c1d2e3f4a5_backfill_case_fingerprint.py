"""backfill case fingerprints

Revision ID: b0c1d2e3f4a5
Revises: a1b2c3d4e5f7
Create Date: 2026-12-03
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from app.services.ingestion import _case_fingerprint

revision: str = "b0c1d2e3f4a5"
down_revision: str | None = "a1b2c3d4e5f7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    rows = bind.execute(
        sa.text("select id, nodeid, name, tags from test_case where fingerprint is null")
    ).mappings().all()
    for row in rows:
        bind.execute(
            sa.text("update test_case set fingerprint = :fingerprint where id = :id"),
            {
                "fingerprint": _case_fingerprint(
                    list(row["tags"] or []), row["name"], row["nodeid"]
                ),
                "id": row["id"],
            },
        )


def downgrade() -> None:
    pass
