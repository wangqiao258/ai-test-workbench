"""AI 机需求工作队列：先领小队列，再按需取详情。"""

from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.deps import SCOPE_ASSETS_READ, require_token_scope
from app.db.models.project import Project
from app.db.session import get_db
from app.schemas.query import RequirementAssociationsOut, RequirementOut, RequirementQueueOut
from app.services.asset_views import requirement_out_one
from app.services.assets import load_requirement
from app.services.associations import requirement_associations
from app.services.requirement_queue import build_requirement_queue

router = APIRouter(prefix="/requirements", tags=["ingest"])


@router.get("/next", response_model=RequirementQueueOut)
def next_requirements(
    limit: int = Query(default=3, ge=1, le=20),
    offset: int = Query(default=0, ge=0),
    tag: str | None = Query(default=None),
    project: Project = Depends(require_token_scope(SCOPE_ASSETS_READ)),
    db: Session = Depends(get_db),
) -> RequirementQueueOut:
    return build_requirement_queue(db, project.id, limit=limit, offset=offset, tag=tag)


@router.get("/{requirement_id}/associations", response_model=RequirementAssociationsOut)
def get_requirement_associations(
    requirement_id: str,
    limit: int = Query(default=5, ge=1, le=10),
    project: Project = Depends(require_token_scope(SCOPE_ASSETS_READ)),
    db: Session = Depends(get_db),
) -> RequirementAssociationsOut:
    load_requirement(db, project.id, requirement_id)
    return requirement_associations(db, project.id, requirement_id, limit=limit)


@router.get("/{requirement_id}", response_model=RequirementOut)
def get_requirement(
    requirement_id: str,
    mode: Literal["full", "outline", "chunk", "search", "section"] = "full",
    q: str | None = Query(default=None, max_length=120),
    chunk: int = Query(default=0, ge=0), before: int = Query(default=1, ge=0, le=20),
    after: int = Query(default=1, ge=0, le=20),
    project: Project = Depends(require_token_scope(SCOPE_ASSETS_READ)),
    db: Session = Depends(get_db),
) -> RequirementOut:
    requirement = load_requirement(db, project.id, requirement_id)
    result = requirement_out_one(db, project.id, requirement)
    if mode == "full":
        return result
    lines = (requirement.content_md or "").splitlines()
    if mode == "outline":
        heads = [f"{i}: {line}" for i, line in enumerate(lines) if line.lstrip().startswith("#")]
        result.content_md = "\n".join(heads or [f"{i}: {line}" for i, line in enumerate(lines[:20])])[:4000]
        return result
    if mode in ("search", "section"):
        chunk = next((i for i, line in enumerate(lines) if q and q.lower() in line.lower()), -1)
        if chunk < 0:
            result.content_md = ""
            return result
        if mode == "section":
            head = next((i for i in range(chunk, -1, -1) if lines[i][:3] in {"# ", "## "}), 0)
            end = next((i for i in range(head + 1, len(lines)) if lines[i][:3] in {"# ", "## "}),
                       len(lines))
            result.content_md = "\n".join(lines[head:end])[:4000]
            return result
    start, end = max(0, chunk - before), min(len(lines), chunk + after + 1)
    while start > 0 and lines[start - 1].strip():
        start -= 1
    while end < len(lines) and lines[end].strip():
        end += 1
    result.content_md = "\n".join(lines[start:end])[:4000]
    return result
