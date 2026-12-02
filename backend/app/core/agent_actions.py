"""AI 接入动作清单：唯一来源，whoami 与 action 详情共用。

路径、方法与权限属于协议；description 属于提示词，统一放在 agent_rules 的数据文件里。
"""

from typing import Any

from app.core.agent_rules import TOOL_RULES
from app.core.defaults import OPERATIONS_PAGE_SIZE, REQUIREMENT_QUEUE_LIMIT
from app.core.deps import (
    SCOPE_ANALYSIS_WRITE,
    SCOPE_ASSETS_READ,
    SCOPE_ASSETS_WRITE,
    SCOPE_CATALOG_WRITE,
    SCOPE_RUNS_READ,
    SCOPE_RUNS_WRITE,
    SCOPE_SPECS_WRITE,
)

SCOPE_ANY = "any"

WORKFLOW_STEPS = (
    "next_requirements", "requirement_detail", "requirement_associations",
    "find_operations", "operation_detail", "upload_specs", "upload_run",
    "read_run_stats", "write_analysis",
)

# 动作只保留协议字段；文案从 TOOL_RULES 注入，避免与提示词各写一份。
_ACTIONS: tuple[dict[str, Any], ...] = (
    {"step": "next_requirements", "method": "GET", "path": "/ingest/v1/requirements/next",
     "query": {"limit": REQUIREMENT_QUEUE_LIMIT}, "scope": SCOPE_ASSETS_READ},
    {"step": "requirement_detail", "method": "GET",
     "path": "/ingest/v1/requirements/{requirement_id}", "scope": SCOPE_ASSETS_READ},
    {"step": "requirement_associations", "method": "GET",
     "path": "/ingest/v1/requirements/{requirement_id}/associations", "scope": SCOPE_ASSETS_READ},
    {"step": "find_operations", "method": "GET", "path": "/ingest/v1/operations",
     "query": {"limit": OPERATIONS_PAGE_SIZE}, "scope": SCOPE_ASSETS_READ},
    {"step": "operation_detail", "method": "GET", "path": "/ingest/v1/operations/{operation_id}",
     "scope": SCOPE_ASSETS_READ},
    {"step": "upload_specs", "method": "POST", "path": "/ingest/v1/specs",
     "scope": SCOPE_SPECS_WRITE},
    {"step": "read_run_stats", "method": "GET", "path": "/ingest/v1/assets/runs",
     "query": {"limit": 20}, "scope": SCOPE_RUNS_READ},
    {"step": "write_analysis", "method": "POST", "path": "/ingest/v1/runs/{run_id}/analysis",
     "scope": SCOPE_ANALYSIS_WRITE},
    {"step": "list_pending_findings", "method": "GET", "path": "/ingest/v1/findings",
     "query": {"status": "pending", "limit": 20}, "scope": SCOPE_RUNS_READ},
    {"step": "read_finding", "method": "GET", "path": "/ingest/v1/findings/{finding_id}",
     "scope": SCOPE_RUNS_READ},
    {"step": "read_defect", "method": "GET", "path": "/ingest/v1/defects/{defect_id}",
     "scope": SCOPE_RUNS_READ},
    {"step": "read_requirements_full", "method": "GET",
     "path": "/ingest/v1/assets/requirements", "scope": SCOPE_ASSETS_READ},
    {"step": "read_openapi", "method": "GET", "path": "/ingest/v1/assets/openapi",
     "scope": SCOPE_ASSETS_READ},
    {"step": "write_requirements", "method": "POST", "path": "/ingest/v1/requirements",
     "scope": SCOPE_ASSETS_WRITE},
    {"step": "write_openapi", "method": "POST", "path": "/ingest/v1/openapi",
     "scope": SCOPE_ASSETS_WRITE},
    {"step": "write_catalog", "method": "POST", "path": "/ingest/v1/catalog",
     "scope": SCOPE_CATALOG_WRITE},
    {"step": "upload_run", "method": "POST", "path": "/ingest/v1/runs",
     "scope": SCOPE_RUNS_WRITE},
    {"step": "upload_artifact", "method": "POST", "path": "/ingest/v1/runs/{run_id}/artifacts",
     "scope": SCOPE_RUNS_WRITE},
    {"step": "job_status", "method": "GET", "path": "/ingest/v1/jobs/{job_id}",
     "scope": SCOPE_ANY},
)

ACTIONS: tuple[dict[str, Any], ...] = tuple(
    {**action, "description": TOOL_RULES[action["step"]]} for action in _ACTIONS
)
