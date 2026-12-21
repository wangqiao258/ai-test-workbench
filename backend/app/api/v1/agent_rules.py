import json
import os
import re
from pathlib import Path
from string import Template
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core import agent_rules
from app.core.agent_actions import ACTIONS
from app.core.agent_rules import (
    CORE_KEYS,
    DEFAULT_RULES,
    RULE_BLOCKS,
    RULE_KEYS,
    resolve_rules,
    validate_rule_text,
)
from app.core.config import get_settings
from app.core.deps import get_current_user, get_membership, require_role
from app.core.errors import ApiError
from app.core.time import utcnow
from app.db.models.identity import AppUser, ProjectMember
from app.db.models.project import Project
from app.db.session import get_db
from app.schemas.agent import PromptPublishIn
from app.schemas.project import AgentRuleOut, AgentRulesIn, AgentRulesOut
from app.services.projects import get_project_or_404

router = APIRouter(prefix="/projects/{project_id}/agent-rules", tags=["projects"])
prompts_router = APIRouter(prefix="/prompts", tags=["prompts"])
ADMIN_ONLY = require_role("admin", message="仅项目管理员可以修改 AI 规则")


def _config(stored: object) -> dict:
    if isinstance(stored, dict):
        return {"mode": stored.get("mode") or "append", "rules": stored.get("rules") or [],
                "overrides": stored.get("overrides") or {}, "disabled": stored.get("disabled") or []}
    return {"mode": "replace" if isinstance(stored, list) else "append",
            "rules": stored if isinstance(stored, list) else [], "overrides": {}, "disabled": []}


def _out(project: Project, payload: AgentRulesIn | None = None, before=None) -> AgentRulesOut:
    config = payload.model_dump() if payload is not None else _config(project.agent_rules)
    after = resolve_rules(config)
    platform = [AgentRuleOut(key=b["key"], text=b["text"], layer=b["layer"],
                             locked=b["key"] in CORE_KEYS) for b in RULE_BLOCKS]
    return AgentRulesOut(
        rules=list(after), defaults=list(DEFAULT_RULES), is_custom=project.agent_rules is not None,
        mode=config["mode"], additions=list(config["rules"]), overrides=dict(config["overrides"]),
        disabled=list(config["disabled"]), platform=platform,
        diff=None if before is None else _diff(before, after),
    )


def _diff(before, after) -> dict[str, list[str]]:
    return {"added": [rule for rule in after if rule not in before],
            "removed": [rule for rule in before if rule not in after]}


def _check(payload: AgentRulesIn) -> None:
    keys = set(payload.overrides) | set(payload.disabled)
    if keys - RULE_KEYS:
        raise ApiError(400, "unknown_rule_key", "规则 key 不存在", {"keys": sorted(keys - RULE_KEYS)})
    if keys & CORE_KEYS:
        raise ApiError(400, "locked_rule", "平台核心规则不可覆盖或禁用", {"keys": sorted(keys & CORE_KEYS)})
@router.get("", response_model=AgentRulesOut)
def get_agent_rules(project_id: UUID, _: ProjectMember = Depends(get_membership),
                    db: Session = Depends(get_db)) -> AgentRulesOut:
    return _out(get_project_or_404(db, project_id))


@router.put("", response_model=AgentRulesOut)
def save_agent_rules(project_id: UUID, payload: AgentRulesIn, dry_run: bool = Query(default=False),
                     _: ProjectMember = Depends(ADMIN_ONLY), db: Session = Depends(get_db)) -> AgentRulesOut:
    project = get_project_or_404(db, project_id)
    _check(payload)
    before = resolve_rules(project.agent_rules)
    if not dry_run:
        project.agent_rules = payload.model_dump()
        db.commit()
    return _out(project, payload, before)


@router.delete("", response_model=AgentRulesOut)
def reset_agent_rules(project_id: UUID, _: ProjectMember = Depends(ADMIN_ONLY),
                      db: Session = Depends(get_db)) -> AgentRulesOut:
    project = get_project_or_404(db, project_id)
    project.agent_rules = None
    db.commit()
    return _out(project)


_TOKEN_REQUIRED = {"secret", "origin", "scopes"}
_TICKET_REQUIRED = {"ref", "origin", "url", "minutes", "expires"}
_PROMPT_REQUIRED = {
    "token_onboarding": _TOKEN_REQUIRED, "token_onboarding_assets": _TOKEN_REQUIRED,
    "finding_ticket": _TICKET_REQUIRED, "defect_ticket": _TICKET_REQUIRED, "ingest_docs": set(),
}


def _prompt_dir() -> Path:
    return Path(get_settings().storage_dir) / "prompts"


def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _active_content() -> dict:
    active = _prompt_dir() / "active.json"
    if active.is_file():
        return _read(active)
    return _read(Path(agent_rules.__file__).parent / "prompts" / "agent_prompts.json")


def _versions() -> list[dict]:
    folder = _prompt_dir() / "versions"
    if not folder.is_dir():
        return []
    records = [(p.stem, _read(p)) for p in sorted(folder.glob("v-*.json"), reverse=True)]
    return [{"id": i, "savedAt": r.get("savedAt"), "savedBy": r.get("savedBy"),
             "note": r.get("note", ""), "version": (r.get("content") or {}).get("version")}
            for i, r in records]


def _validate(data: dict) -> None:
    if not isinstance(data, dict) or not isinstance(data.get("version"), str) or not data["version"]:
        raise ApiError(400, "invalid_prompts", "提示词必须是含 version 的 JSON 对象")
    if set(data.get("tools") or {}) != {action["step"] for action in ACTIONS}:
        raise ApiError(400, "invalid_prompts", "工具说明必须覆盖全部动作")
    rules = data.get("rules") or []
    keys = [item.get("key") for item in rules if isinstance(item, dict)]
    if (not rules or len(keys) != len(rules) or len(keys) != len(set(keys)) or not all(keys)
            or not all(item.get("layer") in {"core", "guidance"} and item.get("text") for item in rules)):
        raise ApiError(400, "invalid_prompts", "规则 key、layer 或正文不合法")
    if not any(item.get("layer") == "core" for item in rules):
        raise ApiError(400, "invalid_prompts", "至少保留一条平台契约规则")
    for item in rules:
        try:
            validate_rule_text(item["text"])
        except ValueError as exc:
            raise ApiError(400, "invalid_prompts", f"规则 {item['key']} 占位符不合法") from exc
    scenes = data.get("scenes") or {}
    for scene, required in _PROMPT_REQUIRED.items():
        text = scenes.get(scene)
        if not isinstance(text, str) or not text:
            raise ApiError(400, "invalid_prompts", f"缺少场景 {scene}")
        names = {m.group("named") or m.group("braced") for m in Template(text).pattern.finditer(text)}
        if not required <= names:
            raise ApiError(400, "invalid_prompts", f"场景 {scene} 缺少占位符")
        try:
            Template(text).substitute({name: "x" for name in names})
        except (KeyError, ValueError) as exc:
            raise ApiError(400, "invalid_prompts", f"场景 {scene} 占位符不合法") from exc


def _state() -> dict:
    content = _active_content()
    source = "runtime" if (_prompt_dir() / "active.json").is_file() else "default"
    return {"source": source, "version": content.get("version"), "content": content, "versions": _versions()}


@prompts_router.get("")
def _get_prompts(_: AppUser = Depends(get_current_user)) -> dict:
    return _state()


@prompts_router.put("")
def _save_prompts(payload: PromptPublishIn, user: AppUser = Depends(get_current_user)) -> dict:
    if payload.action == "activate":
        path = _prompt_dir() / "versions" / f"{payload.version or ''}.json"
        valid = payload.version and re.fullmatch(r"v-\d{8}-\d{6}-\d{6}", payload.version)
        if not valid or not path.is_file():
            raise ApiError(400, "invalid_version", "版本不存在")
        content = _read(path)["content"]
        _validate(content)
    else:
        if payload.content is None:
            raise ApiError(400, "invalid_prompts", "缺少提示词内容")
        content = payload.content
        _validate(content)
        stamp = utcnow().strftime("%Y%m%d-%H%M%S-%f")
        record = {"savedAt": utcnow().isoformat(), "savedBy": user.username,
                  "note": payload.note.strip(), "content": content}
        _write(_prompt_dir() / "versions" / f"v-{stamp}.json", record)
    _write(_prompt_dir() / "active.json", content)
    return _state()
