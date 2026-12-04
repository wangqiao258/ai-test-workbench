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

FULL_LIMIT = 8000


@router.get("/next", response_model=RequirementQueueOut)
def next_requirements(
    limit: int = Query(default=3, ge=1, le=20),
    offset: int = Query(default=0, ge=0),
    project: Project = Depends(require_token_scope(SCOPE_ASSETS_READ)),
    db: Session = Depends(get_db),
) -> RequirementQueueOut:
    return build_requirement_queue(db, project.id, limit=limit, offset=offset)


@router.get("/{requirement_id}/associations", response_model=RequirementAssociationsOut)
def get_requirement_associations(
    requirement_id: str,
    limit: int = Query(default=5, ge=1, le=10),
    project: Project = Depends(require_token_scope(SCOPE_ASSETS_READ)),
    db: Session = Depends(get_db),
) -> RequirementAssociationsOut:
    load_requirement(db, project.id, requirement_id)
    return requirement_associations(db, project.id, requirement_id, limit=limit)


def _nodes(lines: list[str]) -> list[tuple[int, int, int, str]]:
    """每个标题的 (起, 止, 级别, 标题)：止于下一个同级或更高级标题。"""
    heads: list[tuple[int, int, str]] = []
    for index, line in enumerate(lines):
        text = line.lstrip()
        if text.startswith("#"):
            level = len(text) - len(text.lstrip("#"))
            heads.append((index, level, text[level:].strip()))
    nodes: list[tuple[int, int, int, str]] = []
    for index, (start, level, title) in enumerate(heads):
        end = next((h[0] for h in heads[index + 1:] if h[1] <= level), len(lines))
        nodes.append((start, end, level, title))
    return nodes


def _path(nodes: list[tuple[int, int, int, str]], index: int) -> list[str]:
    """从根标题到该节点的标题路径，补齐 AI 读片段时缺失的上下文。"""
    chain, level = [nodes[index][3]], nodes[index][2]
    for j in range(index - 1, -1, -1):
        if nodes[j][2] < level:
            chain.append(nodes[j][3])
            level = nodes[j][2]
    return chain[::-1]


def _read(lines: list[str], start: int, end: int, limit: int) -> tuple[str, bool, int | None]:
    """读 [start, end)，按段落边界在 limit 字符内截断，返回 (正文, 是否截断, 续读行号)。"""
    taken, size, stop = [], 0, end
    for index in range(start, end):
        if size + len(lines[index]) + 1 > limit:
            stop = index
            break
        taken.append(lines[index])
        size += len(lines[index]) + 1
    while stop < end and len(taken) > 1 and taken[-1].strip():
        taken.pop()
        stop -= 1
    return "\n".join(taken), stop < end, (stop if stop < end else None)


@router.get("/{requirement_id}", response_model=RequirementOut)
def get_requirement(
    requirement_id: str,
    mode: Literal["full", "outline", "section", "chunk"] = "full",
    line: int = Query(default=0, ge=0),
    from_line: int = Query(default=0, ge=0),
    level: int = Query(default=0, ge=0, le=6),
    unread: bool = Query(default=False),
    limit: int = Query(default=4000, ge=200, le=20000),
    project: Project = Depends(require_token_scope(SCOPE_ASSETS_READ)),
    db: Session = Depends(get_db),
) -> RequirementOut:
    requirement = load_requirement(db, project.id, requirement_id)
    result = requirement_out_one(db, project.id, requirement)
    text = requirement.content_md or ""
    lines = text.splitlines()
    nodes = _nodes(lines)
    result.total_chars, result.headings = len(text), len(nodes)
    if mode == "full" and result.total_chars <= FULL_LIMIT:
        return result
    if mode in ("full", "outline"):
        result.degraded = mode == "full"
        rows: list[str] = []
        size, stop = 0, None
        marks = set(requirement.read_marks or [])
        for start, end, node_level, title in nodes:
            if start < from_line or (level and node_level > level) or (unread and start in marks):
                continue
            read = "已读 " if start in marks else ""
            chars = sum(len(item) + 1 for item in lines[start:end])
            row = f"{read}{start}-{end} [h{node_level}] {title} ({chars}字)"
            if size + len(row) + 1 > limit:
                stop = start
                break
            rows.append(row)
            size += len(row) + 1
        result.content_md, result.truncated, result.next_line = "\n".join(rows), stop is not None, stop
        return result
    if mode == "section":
        index = max((i for i, node in enumerate(nodes) if node[0] <= line), default=None)
        start, end = (nodes[index][0], nodes[index][1]) if index is not None else (0, len(lines))
        result.path = _path(nodes, index) if index is not None else []
        if index is not None:
            requirement.read_marks = sorted({*(requirement.read_marks or []), start})
            db.commit()
    else:
        start, end = min(line, max(len(lines) - 1, 0)), min(line + 1, len(lines))
        while start > 0 and lines[start - 1].strip():
            start -= 1
        while end < len(lines) and lines[end].strip():
            end += 1
    result.node_lines = [start, end]
    result.content_md, result.truncated, result.next_line = _read(lines, max(start, from_line), end, limit)
    return result
