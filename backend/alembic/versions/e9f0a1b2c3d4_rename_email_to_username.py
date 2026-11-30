"""rename app_user email to username

Revision ID: e9f0a1b2c3d4
Revises: d8e9f0a1b2c3
Create Date: 2026-11-30
"""

from alembic import op
import sqlalchemy as sa

revision = "e9f0a1b2c3d4"
down_revision = "d8e9f0a1b2c3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column(
        "app_user",
        "email",
        new_column_name="username",
        existing_type=sa.String(length=255),
        existing_nullable=False,
    )
    op.execute("ALTER TABLE app_user RENAME CONSTRAINT uq_app_user_email TO uq_app_user_username")
    bind = op.get_bind()
    rows = bind.execute(
        sa.text("SELECT id, username FROM app_user ORDER BY created_at, id")
    ).fetchall()
    used: set[str] = set()
    for row in rows:
        base = row.username.split("@", 1)[0].strip().lower() or row.username.strip().lower() or "user"
        candidate = base
        suffix = 2
        while candidate in used:
            candidate = f"{base}-{suffix}"
            suffix += 1
        used.add(candidate)
        bind.execute(
            sa.text("UPDATE app_user SET username = :username WHERE id = :id"),
            {"username": candidate, "id": row.id},
        )


def downgrade() -> None:
    # 只恢复列名，不还原原始邮箱。
    op.execute("ALTER TABLE app_user RENAME CONSTRAINT uq_app_user_username TO uq_app_user_email")
    op.alter_column(
        "app_user",
        "username",
        new_column_name="email",
        existing_type=sa.String(length=255),
        existing_nullable=False,
    )
