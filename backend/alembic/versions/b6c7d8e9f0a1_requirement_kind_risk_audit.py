"""add requirement kind and platform security audit document

Revision ID: b6c7d8e9f0a1
Revises: a5b6c7d8e9f0
Create Date: 2026-12-05
"""

import json
import uuid

from alembic import op
import sqlalchemy as sa

from app.services.requirement_doc import RequirementDoc

revision = "b6c7d8e9f0a1"
down_revision = "a5b6c7d8e9f0"
branch_labels = None
depends_on = None

RISK_ID = "平台安全审计"
RISK_CONTENT = """# 平台安全审计

横切安全测试的统一归属：认证、授权、租户隔离、敏感信息与输入健壮性。风险用例必须关联本文档的具体章节。

## 认证与令牌

未携带令牌、无效令牌、登出后令牌失效、管理控制台与 OpenAPI 不得匿名访问。

## 越权与租户隔离

低权限账号访问基础设施配置、登录日志、角色、用户、租户页面必须被拒绝；跨租户令牌不得读写其它租户数据。

## 敏感信息泄露

配置、导航、文件等响应不得返回明文凭据、不可见配置值或内部存储细节。

## 注入与输入健壮性

用户名筛选不得 SQL 注入；非法 ID、缺失必填字段、超大分页应返回受控错误，而不是 500。

## 文件与存储安全

文件客户端必须指向真实存储；正常上传可用且不泄露内部路径或凭据。
"""

_SECTIONS = (
    ("认证与令牌", ("without_token", "invalid_token", "logout", "druid",
                    "openapi_is_not_public", "captcha", "does_not_bypass_auth")),
    ("越权与租户隔离", ("low_privilege", "requires_permission", "tenant_mismatch")),
    ("敏感信息泄露", ("leak", "plaintext_credentials")),
    ("注入与输入健壮性", ("sql_injectable", "invalid_id", "validation_error", "page_size")),
    ("文件与存储安全", ("real_storage", "upload_normal_file")),
)


def _section_title(nodeid: str) -> str:
    for title, needles in _SECTIONS:
        if any(needle in nodeid for needle in needles):
            return title
    return ""


def _ensure_risk_doc(conn, project_id) -> RequirementDoc:
    conn.execute(
        sa.text(
            """
            INSERT INTO requirement
              (id, project_id, external_id, kind, title, version, tags, owner,
               content_md, updated_at, created_at)
            VALUES
              (:id, :project_id, :external_id, 'risk', :title, '', CAST(:tags AS json), '',
               :content, now(), now())
            ON CONFLICT (project_id, external_id) DO NOTHING
            """
        ),
        {
            "id": uuid.uuid4(),
            "project_id": project_id,
            "external_id": RISK_ID,
            "title": RISK_ID,
            "tags": json.dumps([], ensure_ascii=False),
            "content": RISK_CONTENT,
        },
    )
    existing = conn.execute(
        sa.text(
            "SELECT content_md FROM requirement"
            " WHERE project_id = :project_id AND external_id = :external_id"
        ),
        {"project_id": project_id, "external_id": RISK_ID},
    ).scalar()
    return RequirementDoc(existing or "")


def upgrade() -> None:
    op.add_column(
        "requirement",
        sa.Column("kind", sa.String(length=16), nullable=False, server_default="business"),
    )
    conn = op.get_bind()
    rows = conn.execute(
        sa.text(
            """
            SELECT DISTINCT project_id, nodeid FROM test_case
            WHERE nodeid LIKE '%security_audit::%' OR scope = 'risk'
            """
        )
    ).all()
    docs: dict = {}
    for project_id, nodeid in rows:
        title = _section_title(nodeid)
        if not title:
            continue
        doc = docs.get(project_id) or _ensure_risk_doc(conn, project_id)
        docs[project_id] = doc
        node = next((item for item in doc.nodes if item.title == title), None)
        if node is None:
            continue
        case = conn.execute(
            sa.text(
                "SELECT id FROM test_case"
                " WHERE project_id = :project_id AND nodeid = :nodeid"
            ),
            {"project_id": project_id, "nodeid": nodeid},
        ).first()
        if case is None:
            continue
        conn.execute(
            sa.text(
                "DELETE FROM case_requirement_marker"
                " WHERE case_id = :case_id AND source = 'marker'"
            ),
            {"case_id": case[0]},
        )
        conn.execute(
            sa.text(
                """
                INSERT INTO case_requirement_marker
                  (id, project_id, case_id, requirement_external_id, section_key,
                   section_hash, section_title, section_path, line_start, line_end,
                   source, created_at)
                VALUES
                  (:id, :project_id, :case_id, :external_id, :key, :digest, :title,
                   CAST(:path AS json), :start, :end, 'marker', now())
                """
            ),
            {
                "id": uuid.uuid4(),
                "project_id": project_id,
                "case_id": case[0],
                "external_id": RISK_ID,
                "key": node.key,
                "digest": doc.section_hash(node),
                "title": node.title,
                "path": json.dumps(list(node.path), ensure_ascii=False),
                "start": node.start,
                "end": node.end,
            },
        )
        conn.execute(
            sa.text(
                "UPDATE test_case SET scope = 'risk'"
                " WHERE project_id = :project_id AND nodeid = :nodeid"
            ),
            {"project_id": project_id, "nodeid": nodeid},
        )
        conn.execute(
            sa.text(
                """
                UPDATE finding
                SET requirement_external_id = :external_id,
                    requirement_section_key = :key, scope = 'risk'
                WHERE project_id = :project_id AND nodeid = :nodeid
                """
            ),
            {"external_id": RISK_ID, "key": node.key,
             "project_id": project_id, "nodeid": nodeid},
        )


def downgrade() -> None:
    op.drop_column("requirement", "kind")
