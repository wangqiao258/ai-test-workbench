"""AI 机发现项目、测试入口、规则与动作清单。"""

from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.agent_actions import ACTIONS, SCOPE_ANY, WORKFLOW_STEPS
from app.core.agent_rules import (
    CORE_KEYS,
    MANIFEST_VERSION,
    PROMPT_VERSION,
    RULE_BLOCKS,
    SCENES,
    normalize_origin,
    render_prompt,
    resolve_rules,
)
from app.core.deps import SCOPE_SECRETS_READ, ReadContext, get_read_context
from app.core.time import utcnow
from app.db.models.case import TestCase
from app.db.models.project import ProjectSecret
from app.db.session import get_db

router = APIRouter(tags=["ingest"])


def _dedup_stats(db: Session, project_id) -> tuple[int, int, int]:
    case_total, covered = db.execute(select(
        func.count(TestCase.id), func.count(TestCase.fingerprint),
    ).where(TestCase.project_id == project_id)).one()
    duplicate_groups = db.scalar(select(func.count()).select_from(
        select(TestCase.fingerprint)
        .where(TestCase.project_id == project_id, TestCase.fingerprint.is_not(None))
        .group_by(TestCase.fingerprint).having(func.count() > 1).subquery()
    ))
    return case_total, covered, duplicate_groups


@router.get("/whoami")
def whoami(
    request: Request,
    context: ReadContext = Depends(get_read_context),
    include_prompt: bool = Query(default=False),
    origin: str | None = Query(default=None),
    view: Literal["full", "brief"] = "full",
    steps: str | None = Query(default=None, description="只返回指定动作，逗号分隔"),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    scopes = sorted(context.scopes)
    permitted = [action for action in ACTIONS
                 if action["scope"] == SCOPE_ANY or action["scope"] in context.scopes]
    wanted = {step.strip() for step in (steps or "").split(",") if step.strip()}
    permitted = [action for action in permitted if not wanted or action["step"] in wanted]
    by_step = {action["step"]: action for action in permitted}
    workflow = [by_step[step] for step in WORKFLOW_STEPS if step in by_step]
    ordered = workflow + [
        action for action in permitted if action["step"] not in WORKFLOW_STEPS
    ]
    actions = [{**action, "detail": f"/ingest/v1/actions/{action['step']}"} for action in ordered]
    brief_actions = [{k: a[k] for k in ("step", "method", "path", "scope")} for a in actions]
    custom_rules = context.project.agent_rules
    rules = list(resolve_rules(custom_rules))
    assets_only = scopes and all(scope.startswith("assets:") for scope in scopes)
    scene = f"{context.ticket_resource.split(':', 1)[0]}_ticket" if context.ticket_resource else (
        "token_onboarding_assets" if assets_only else "token_onboarding"
    )
    layers = {
        "platform": [block["key"] for block in RULE_BLOCKS if block["key"] in CORE_KEYS],
        "workflow": [action["step"] for action in workflow],
        "tools": [action["step"] for action in ordered],
        "project": (
            custom_rules if isinstance(custom_rules, (dict, list)) else {"mode": "append", "rules": []}
        ),
        "scene": {"current": scene, "version": PROMPT_VERSION, "available": SCENES},
    }
    secrets: list[dict[str, Any]] = []
    if SCOPE_SECRETS_READ in context.scopes:
        now = utcnow()
        items = db.scalars(
            select(ProjectSecret).where(ProjectSecret.project_id == context.project.id)
            .order_by(ProjectSecret.key)
        ).all()
        secrets = [{"key": item.key, "description": item.description,
                    "expiresAt": item.expires_at.isoformat() if item.expires_at else None,
                    "expired": item.expires_at is not None and item.expires_at <= now} for item in items]
    prompt = None
    if include_prompt and (secret := request.headers.get("X-Project-Token")):
        prompt = render_prompt(
            "token_onboarding_assets" if assets_only else "token_onboarding",
            secret=secret,
            origin=normalize_origin(origin, str(request.base_url)),
            scopes="、".join(scopes) or "未知",
        )
    case_total, covered, duplicate_groups = _dedup_stats(db, context.project.id)
    return {
        "project": {
            "id": str(context.project.id),
            "name": context.project.name,
            "entries": [{"name": str(item.get("name") or ""), "url": str(item.get("url") or ""),
                         "note": str(item.get("note") or "")}
                        for item in (context.project.entries or []) if isinstance(item, dict)],
            "testRepo": {"url": context.project.test_repo_url, "ref": context.project.test_repo_ref or None}
            if context.project.test_repo_url else None,
            "casePolicy": context.project.case_policy,
        },
        "dedup": {} if view == "brief" else {"caseTotal": case_total, "fingerprintCovered": covered,
                                             "duplicateFingerprintGroups": duplicate_groups},
        "auth": "ticket" if context.ticket_resource else "token",
        "ticket": ({"resource": context.ticket_resource, "run": context.ticket_run,
                    "nodeid": context.ticket_nodeid} if context.ticket_resource else None),
        "token": {"scopes": scopes},
        "manifestVersion": MANIFEST_VERSION,
        "layers": {} if view == "brief" else layers,
        "prompt": prompt,
        "promptVersion": PROMPT_VERSION,
        "start": workflow[0]["step"] if workflow else None,
        "actions": brief_actions if view == "brief" else actions,
        "rules": rules,
        "rulesSource": "custom" if custom_rules is not None else "default",
        "secrets": [] if view == "brief" else secrets,
        "docs": {"swagger": "/ingest/docs", "actions": "/ingest/v1/actions/{step}"},
    }
