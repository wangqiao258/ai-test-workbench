from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.agent_rules import (
    CORE_KEYS,
    DEFAULT_RULES,
    RULE_BLOCKS,
    RULE_KEYS,
    resolve_rules,
    rules_diff,
)
from app.core.deps import get_membership, require_role
from app.core.errors import ApiError
from app.db.models.identity import ProjectMember
from app.db.models.project import Project
from app.db.session import get_db
from app.schemas.project import AgentRuleOut, AgentRulesIn, AgentRulesOut
from app.services.projects import get_project_or_404

router = APIRouter(prefix="/projects/{project_id}/agent-rules", tags=["projects"])
ADMIN_ONLY = require_role("admin", message="仅项目管理员可以修改 AI 规则")


def _config(stored: object) -> dict:
    if isinstance(stored, list):
        return {"mode": "replace", "rules": stored, "overrides": {}, "disabled": []}
    if not isinstance(stored, dict):
        return {"mode": "append", "rules": [], "overrides": {}, "disabled": []}
    return {"mode": stored.get("mode") or "append", "rules": stored.get("rules") or [],
            "overrides": stored.get("overrides") or {}, "disabled": stored.get("disabled") or []}


def _out(project: Project, payload: AgentRulesIn | None = None, before=None) -> AgentRulesOut:
    config = payload.model_dump() if payload is not None else _config(project.agent_rules)
    after = resolve_rules(config)
    platform = [
        AgentRuleOut(
            key=block["key"], text=block["text"], layer=block["layer"],
            locked=block["key"] in CORE_KEYS,
        )
        for block in RULE_BLOCKS
    ]
    return AgentRulesOut(
        rules=list(after),
        defaults=list(DEFAULT_RULES),
        is_custom=project.agent_rules is not None,
        mode=config["mode"],
        additions=list(config["rules"]),
        overrides=dict(config["overrides"]),
        disabled=list(config["disabled"]),
        platform=platform,
        diff=None if before is None else rules_diff(before, after),
    )


def _check(payload: AgentRulesIn) -> None:
    keys = set(payload.overrides) | set(payload.disabled)
    unknown = keys - RULE_KEYS
    if unknown:
        raise ApiError(400, "unknown_rule_key", "规则 key 不存在", {"keys": sorted(unknown)})
    locked = keys & CORE_KEYS
    if locked:
        raise ApiError(400, "locked_rule", "平台核心规则不可覆盖或禁用", {"keys": sorted(locked)})


@router.get("", response_model=AgentRulesOut)
def get_agent_rules(
    project_id: UUID,
    _: ProjectMember = Depends(get_membership),
    db: Session = Depends(get_db),
) -> AgentRulesOut:
    return _out(get_project_or_404(db, project_id))


@router.put("", response_model=AgentRulesOut)
def save_agent_rules(
    project_id: UUID,
    payload: AgentRulesIn,
    dry_run: bool = Query(default=False),
    _: ProjectMember = Depends(ADMIN_ONLY),
    db: Session = Depends(get_db),
) -> AgentRulesOut:
    project = get_project_or_404(db, project_id)
    _check(payload)
    before = resolve_rules(project.agent_rules)
    if not dry_run:
        project.agent_rules = payload.model_dump()
        db.commit()
    return _out(project, payload, before)


@router.delete("", response_model=AgentRulesOut)
def reset_agent_rules(
    project_id: UUID,
    _: ProjectMember = Depends(ADMIN_ONLY),
    db: Session = Depends(get_db),
) -> AgentRulesOut:
    project = get_project_or_404(db, project_id)
    project.agent_rules = None
    db.commit()
    return _out(project)
