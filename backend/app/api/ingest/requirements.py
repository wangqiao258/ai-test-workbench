"""AI 机工单入口与需求详情：先领一张格子工单，再按需读章节。"""

from typing import Literal

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.core.deps import (
    SCOPE_ASSETS_READ,
    TokenContext,
    get_token_context,
    require_token_scope,
)
from app.db.models.project import Project
from app.db.session import get_db
from app.schemas.query import RequirementOut, TicketOut
from app.services.asset_views import requirement_out_one
from app.services.assets import load_requirement
from app.services.requirement_doc import RequirementDoc
from app.services.requirement_queue import claim_next_ticket, ticket_out

router = APIRouter(tags=["ingest"])

FULL_LIMIT = 8000


@router.get("/tickets/next", response_model=TicketOut)
def next_ticket(
    project: Project = Depends(require_token_scope(SCOPE_ASSETS_READ)),
    context: TokenContext = Depends(get_token_context),
    db: Session = Depends(get_db),
) -> TicketOut | Response:
    ticket = claim_next_ticket(db, project.id, context.token_id)
    if ticket is None:
        db.commit()
        return Response(status_code=204)
    result = ticket_out(ticket)
    db.commit()
    return result


@router.get("/requirements/{requirement_id}", response_model=RequirementOut)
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
