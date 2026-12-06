"""add partial unique index for active work ticket cell

同一「场景 × 手段」格子只允许一张活跃单，原先仅靠 claim_next_ticket 先查后建，
两个令牌并发进来会各建一张。下沉到数据库唯一索引后由数据库拦截。

Revision ID: b9c0d1e2f3a4
Revises: a8b9c0d1e2f3
Create Date: 2026-12-06
"""

from alembic import op

revision = "b9c0d1e2f3a4"
down_revision = "a8b9c0d1e2f3"
branch_labels = None
depends_on = None

INDEX = "uq_work_ticket_active_cell"


def upgrade() -> None:
    op.execute(
        f"CREATE UNIQUE INDEX {INDEX} ON work_ticket (project_id, scenario_key, method)"
        " WHERE status IN ('open', 'claimed', 'rework')"
    )


def downgrade() -> None:
    op.execute(f"DROP INDEX IF EXISTS {INDEX}")
