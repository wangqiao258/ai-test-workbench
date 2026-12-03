"""AI 机发现项目、测试入口、规则与动作清单。"""

import hashlib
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
from app.db.models.asset import OpenApiDoc, Operation
from app.db.models.case import TestCase
from app.db.models.project import ProjectSecret
from app.db.session import get_db

router = APIRouter(tags=["ingest"])


def _dedup_stats(db: Session, project_id) -> tuple[int, int, int]:
    counts = select(func.count(TestCase.id), func.count(TestCase.fingerprint)).where(
        TestCase.project_id == project_id)
    groups = select(TestCase.fingerprint).where(
        TestCase.project_id == project_id, TestCase.fingerprint.is_not(None)
    ).group_by(TestCase.fingerprint).having(func.count() > 1).subquery()
    return (*db.execute(counts).one(), db.scalar(select(func.count()).select_from(groups)))


def _readiness(db: Session, project) -> dict:
    ops = db.scalar(select(func.count(Operation.id)).where(Operation.project_id == project.id))
    docs = db.scalar(select(func.count(OpenApiDoc.id)).where(OpenApiDoc.project_id == project.id))
    return {"openapiDocs": docs, "operations": ops, "testRepo": bool(project.test_repo_url),
            "entries": len(project.entries or []), "suggested": [] if ops else ["write_openapi"]}


@router.get("/whoami")
def whoami(
    request: Request,
    context: ReadContext = Depends(get_read_context),
    include_prompt: bool = Query(default=False),
    origin: str | None = Query(default=None),
    view: Literal["full", "brief"] = "full",
    steps: str | None = Query(default=None, description="只返回指定动作，逗号分隔"),
    sections: str | None = Query(default=None, description="只返回指定分区，逗号分隔"),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    scopes = sorted(context.scopes)
    permitted = [a for a in ACTIONS if a["scope"] == SCOPE_ANY or a["scope"] in context.scopes]
    wanted = {s.strip() for s in (steps or "").split(",") if s.strip()}
    permitted = [a for a in permitted if not wanted or a["step"] in wanted]
    by_step = {a["step"]: a for a in permitted}
    workflow = [by_step[s] for s in WORKFLOW_STEPS if s in by_step]
    ordered = workflow + [a for a in permitted if a["step"] not in WORKFLOW_STEPS]
    actions = [{**a, "detail": f"/ingest/v1/actions/{a['step']}?view=compact"} for a in ordered]
    brief_actions = [{k: a[k] for k in ("step", "method", "path", "scope")} for a in actions]
    custom_rules = context.project.agent_rules
    rules = list(resolve_rules(custom_rules))
    rules_hash = hashlib.sha256("\n".join(rules).encode()).hexdigest()[:16]
    assets_only = scopes and all(s.startswith("assets:") for s in scopes)
    scene = f"{context.ticket_resource.split(':', 1)[0]}_ticket" if context.ticket_resource else (
        "token_onboarding_assets" if assets_only else "token_onboarding")
    layers = {
        "platform": [b["key"] for b in RULE_BLOCKS if b["key"] in CORE_KEYS],
        "workflow": [a["step"] for a in workflow],
        "tools": [a["step"] for a in ordered],
        "project": custom_rules if isinstance(custom_rules, (dict, list)) else {"mode":"append","rules":[]},
        "scene": {"current": scene, "version": PROMPT_VERSION, "available": SCENES},
    }
    readiness = _readiness(db, context.project)
    secrets: list[dict[str, Any]] = []
    if SCOPE_SECRETS_READ in context.scopes:
        items = db.scalars(select(ProjectSecret).where(
            ProjectSecret.project_id == context.project.id).order_by(ProjectSecret.key)).all()
        secrets = [{"key": i.key, "description": i.description,
                    "expiresAt": i.expires_at.isoformat() if i.expires_at else None,
                    "expired": i.expires_at is not None and i.expires_at <= utcnow()} for i in items]
    prompt = None
    if include_prompt and (secret := request.headers.get("X-Project-Token")):
        prompt = render_prompt(
            "token_onboarding_assets" if assets_only else "token_onboarding", secret=secret,
            origin=normalize_origin(origin, str(request.base_url)), scopes="、".join(scopes) or "未知")
    case_total, covered, duplicate_groups = _dedup_stats(db, context.project.id)
    entries = [{"name": str(i.get("name") or ""), "url": str(i.get("url") or ""),
                "note": str(i.get("note") or "")}
               for i in (context.project.entries or []) if isinstance(i, dict)]
    project = {
        "id": str(context.project.id), "name": context.project.name, "entries": entries,
        "testRepo": {"url": context.project.test_repo_url,
                     "ref": context.project.test_repo_ref or None}
        if context.project.test_repo_url else None,
        "casePolicy": context.project.case_policy,
    }
    payload = {
        "project": project,
        "readiness": readiness,
        "dedup": {} if view == "brief" else {"caseTotal": case_total,
                                             "fingerprintCovered": covered,
                                             "duplicateFingerprintGroups": duplicate_groups},
        "auth": "ticket" if context.ticket_resource else "token",
        "ticket": {"resource": context.ticket_resource, "run": context.ticket_run,
                   "nodeid": context.ticket_nodeid} if context.ticket_resource else None,
        "token": {"scopes": scopes},
        "manifestVersion": MANIFEST_VERSION,
        "layers": {} if view == "brief" else layers,
        "prompt": prompt,
        "promptVersion": PROMPT_VERSION,
        "start": workflow[0]["step"] if workflow else None,
        "actions": brief_actions if view == "brief" else actions,
        "rules": rules,
        "rulesHash": rules_hash,
        "rulesSource": "custom" if custom_rules is not None else "default",
        "secrets": [] if view == "brief" else secrets,
        "docs": {"swagger": "/ingest/docs", "actions": "/ingest/v1/actions/{step}"},
    }
    parts = {s.strip() for s in (sections or "").split(",") if s.strip()}
    if not parts:
        return payload
    keep = {"manifestVersion", "promptVersion", "auth", "token", "start", "docs"}
    return {key: value for key, value in payload.items() if key in parts or key in keep}
