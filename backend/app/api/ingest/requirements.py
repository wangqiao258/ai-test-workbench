"""AI 机需求工作队列：先领小队列，再按需取详情。"""

from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.deps import SCOPE_ASSETS_READ, require_token_scope
from app.db.models.project import Project
from app.db.session import get_db
from app.schemas.query import RequirementOut, RequirementQueueOut
from app.services.asset_views import requirement_out_one
from app.services.assets import load_requirement
from app.services.requirement_doc import RequirementDoc
from app.services.requirement_queue import build_requirement_queue

router = APIRouter(prefix="/requirements", tags=["ingest"])

FULL_LIMIT = 8000


@router.get("/next", response_model=RequirementQueueOut)
def next_requirements(
    limit: int = Query(default=3, ge=1, le=20),
    offset: int = Query(default=0, ge=0),
    project: Project = Depends(require_token_scope(SCOPE_ASSETS_READ)),
    db: Session = Depends(get_db),
) -> RequirementQueueOut:
    return build_requirement_queue(db, project.id, limit=limit, offset=offset)


@router.get("/{requirement_id}", response_model=RequirementOut)
def get_requirement(
    requirement_id: str,
    mode: Literal["full", "outline", "section"] = "full",
    line: int = Query(default=0, ge=0),
    from_line: int = Query(default=0, ge=0),
    level: int = Query(default=0, ge=0, le=6),
    limit: int = Query(default=4000, ge=200, le=20000),
    project: Project = Depends(require_token_scope(SCOPE_ASSETS_READ)),
    db: Session = Depends(get_db),
) -> RequirementOut:
    requirement = load_requirement(db, project.id, requirement_id)
    result = requirement_out_one(db, project.id, requirement)
    text = requirement.content_md or ""
    doc = RequirementDoc(text)
    result.total_chars, result.headings = len(text), len(doc.nodes)
    if mode == "full" and result.total_chars <= FULL_LIMIT:
        return result
    if mode in ("full", "outline"):
        result.degraded = mode == "full"
        rows: list[str] = []
        size, stop = 0, None
        for node in doc.nodes:
            if node.start < from_line or (level and node.level > level):
                continue
            row = (
                f"{node.start}-{node.end} [h{node.level}] {node.title} "
                f"({node.chars}字) #{node.key}"
            )
            if size + len(row) + 1 > limit:
                stop = node.start
                break
            rows.append(row)
            size += len(row) + 1
        result.content_md = "\n".join(rows)
        result.truncated, result.next_line = stop is not None, stop
        return result
    node = doc.at_line(line)
    if node is None:
        start, end = 0, len(doc.lines)
        result.path = []
    else:
        start, end = node.start, node.end
        result.path = list(node.path)
        result.node_key = node.key
    result.node_lines = [start, end]
    result.content_md, result.truncated, result.next_line = doc.read(
        max(start, from_line), end, limit
    )
    return result
