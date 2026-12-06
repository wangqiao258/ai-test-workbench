"""add variant_key to case scenario marker

给「场景 × 验证手段」格子引入变体维度：同一格子的同一变体只能登记一条用例。
这是替代"每条用例数上限"的防刷约束——上限只能拦住"第 N+1 条"，拦不住
`test_x_1` / `test_x_2` 这类同族变种；变体唯一索引让重复变体在结构上无法占位，
而真正不同的变体（如权限的低权限/跨租户/未登录）仍可各占一条。

部分索引只约束非空变体：历史 marker 的 variant_key 为空串，不受影响。

Revision ID: c2d3e4f5a6b7
Revises: b9c0d1e2f3a4
Create Date: 2026-12-06
"""

from alembic import op
import sqlalchemy as sa

revision = "c2d3e4f5a6b7"
down_revision = "b9c0d1e2f3a4"
branch_labels = None
depends_on = None

INDEX = "uq_case_scenario_marker_cell_variant"


def upgrade() -> None:
    op.add_column(
        "case_scenario_marker",
        sa.Column("variant_key", sa.String(length=24), nullable=False, server_default=""),
    )
    op.execute(
        f"CREATE UNIQUE INDEX {INDEX} ON case_scenario_marker"
        " (project_id, scenario_key, method, variant_key)"
        " WHERE variant_key <> ''"
    )


def downgrade() -> None:
    op.execute(f"DROP INDEX IF EXISTS {INDEX}")
    op.drop_column("case_scenario_marker", "variant_key")
