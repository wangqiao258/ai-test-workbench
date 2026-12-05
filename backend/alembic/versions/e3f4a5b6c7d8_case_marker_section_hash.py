"""add case requirement section hash

Revision ID: e3f4a5b6c7d8
Revises: d2e3f4a5b6c7
Create Date: 2026-12-05
"""

from alembic import op
import sqlalchemy as sa

from app.services.requirement_doc import RequirementDoc

revision = "e3f4a5b6c7d8"
down_revision = "d2e3f4a5b6c7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "case_requirement_marker",
        sa.Column("section_hash", sa.String(length=32), nullable=False, server_default=""),
    )
    conn = op.get_bind()
    rows = conn.execute(sa.text("select external_id, content_md from requirement")).all()
    docs = {external_id: RequirementDoc(content_md or "") for external_id, content_md in rows}
    markers = conn.execute(
        sa.text("select id, requirement_external_id, section_key from case_requirement_marker")
    ).all()
    for marker_id, external_id, section_key in markers:
        doc = docs.get(external_id)
        node = doc.by_key.get(section_key) if doc is not None and section_key else None
        digest = doc.section_hash(node) if doc is not None and node is not None else ""
        conn.execute(
            sa.text("update case_requirement_marker set section_hash = :digest where id = :id"),
            {"digest": digest, "id": marker_id},
        )


def downgrade() -> None:
    op.drop_column("case_requirement_marker", "section_hash")
