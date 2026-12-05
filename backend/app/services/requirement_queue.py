"""按覆盖缺口与风险生成 AI 需求工作队列，避免把全部需求一次塞进上下文。"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.time import utcnow
from app.db.models.analysis import Finding
from app.db.models.asset import Requirement
from app.db.models.case import CaseRequirementMarker, TestCase
from app.schemas.query import RequirementQueueItem, RequirementQueueOut
from app.services.asset_views import STATUS_RANK
from app.services.requirement_doc import RequirementDoc

_STALE_AFTER = timedelta(days=14)


@dataclass
class _Candidate:
    requirement: Requirement
    priority: str
    reason: str
    score: int
    case_count: int
    last_status: str | None
    last_run_at: datetime | None
    node_count: int
    mapped_nodes: int
    verified_nodes: int
    unverified_nodes: int
    next_action: str


def _case_stats(db: Session, project_id: UUID) -> dict[str, dict]:
    rows = db.execute(
        select(
            CaseRequirementMarker.requirement_external_id,
            CaseRequirementMarker.section_key,
            TestCase.last_status,
            TestCase.last_run_at,
            TestCase.file, TestCase.name, TestCase.archived_at, TestCase.nodeid,
        )
        .join(TestCase, TestCase.id == CaseRequirementMarker.case_id)
        .where(CaseRequirementMarker.project_id == project_id)
    ).all()
    stats: dict[str, dict] = defaultdict(
        lambda: {"keys": set(), "section_keys": set(), "worst": None, "last": None,
                 "section_stats": defaultdict(lambda: {"worst": None, "last": None})}
    )
    for requirement_id, section_key, status, last_run_at, file, name, archived_at, nodeid in rows:
        if archived_at is not None:
            continue
        bucket = stats[requirement_id]
        if section_key:
            bucket["section_keys"].add(section_key)
            section = bucket["section_stats"][section_key]
            if status and STATUS_RANK.get(status, 0) > STATUS_RANK.get(section["worst"], 0):
                section["worst"] = status
            if last_run_at and (section["last"] is None or last_run_at > section["last"]):
                section["last"] = last_run_at
        bucket["keys"].add(f"{file.replace(chr(92), '/').rsplit('/', 1)[-1]}::{name}" if name else nodeid)
        if status and STATUS_RANK.get(status, 0) > STATUS_RANK.get(bucket["worst"], 0):
            bucket["worst"] = status
        if last_run_at and (bucket["last"] is None or last_run_at > bucket["last"]):
            bucket["last"] = last_run_at
    for bucket in stats.values():
        bucket["count"] = len(bucket.pop("keys"))
    return stats


def _candidate(requirement: Requirement, stats: dict, now: datetime) -> _Candidate:
    case_count = stats["count"]
    last_status = stats["worst"]
    last_run_at = stats["last"]
    doc = RequirementDoc(requirement.content_md or "")
    leaves = doc.leaves()
    node_count = len(leaves)
    section_keys = stats.get("section_keys", set())
    mapped_nodes = len({node.key for node in leaves} & section_keys)
    uncovered = node_count - mapped_nodes
    section_stats = stats.get("section_stats", {})
    verified_keys = {
        key for key, section in section_stats.items()
        if section.get("worst") == "passed" and section.get("last") is not None
        and section["last"] >= requirement.updated_at and now - section["last"] <= _STALE_AFTER
    }
    verified_nodes = len({node.key for node in leaves} & verified_keys)
    if node_count and case_count and not section_keys:
        mapped_nodes = node_count
        verified_nodes = 0
        priority, reason, score = "medium", f"已关联整篇，建议细化 {node_count} 个章节", 20
    elif node_count and uncovered:
        mostly = uncovered * 2 > node_count
        priority = "high" if mapped_nodes == 0 or mostly else "medium"
        score = 100 if mapped_nodes == 0 else (85 if mostly else 50)
        reason = (f"仍有 {node_count} 个章节未被用例覆盖" if mapped_nodes == 0
                  else f"仍有 {uncovered}/{node_count} 个章节未覆盖")
    elif case_count == 0:
        priority, reason, score = "high", "未被用例覆盖", 100
    elif last_status in ("failed", "error"):
        priority, reason, score = "high", "最近运行失败", 80
    elif last_run_at is None:
        priority, reason, score = "medium", "关联用例从未运行", 60
    elif now - last_run_at > _STALE_AFTER:
        priority, reason, score = "medium", "覆盖已超过 14 天", 40
    elif requirement.updated_at > last_run_at:
        priority, reason, score = "medium", "需求在最近运行后更新", 30
    else:
        priority, reason, score = "low", "常规覆盖", 10

    score += max(0, 5 - min(case_count, 5))
    unverified_nodes = mapped_nodes - verified_nodes
    next_action = "generate_cases" if uncovered else "run_cases" if unverified_nodes else "none"
    return _Candidate(
        requirement=requirement, priority=priority, reason=reason, score=score,
        case_count=case_count, last_status=last_status, last_run_at=last_run_at,
        node_count=node_count, mapped_nodes=mapped_nodes, verified_nodes=verified_nodes,
        unverified_nodes=unverified_nodes, next_action=next_action,
    )


def build_requirement_queue(
    db: Session, project_id: UUID, *, limit: int, offset: int
) -> RequirementQueueOut:
    requirements = list(db.scalars(select(Requirement).where(Requirement.project_id == project_id)))
    case_stats = _case_stats(db, project_id)
    now = utcnow()
    candidates = [
        _candidate(
            item,
            case_stats.get(
                item.external_id,
                {"count": 0, "worst": None, "last": None, "section_keys": set()},
            ),
            now,
        )
        for item in requirements
    ]
    candidates.sort(key=lambda item: (
        -item.score, -item.requirement.updated_at.timestamp(), item.requirement.external_id))
    ordered = candidates
    page = ordered[offset : offset + limit]
    next_offset = offset + limit if offset + limit < len(ordered) else None
    need_cases = sum(1 for item in ordered if item.next_action == "generate_cases")
    need_run = sum(1 for item in ordered if item.next_action == "run_cases")
    verified = sum(1 for item in ordered if item.next_action == "none")
    pending = db.scalar(select(func.count(Finding.id)).where(
        Finding.project_id == project_id, Finding.is_cluster_root.is_(True),
        Finding.status == "pending")) or 0
    next_action = ("generate_cases" if need_cases else "run_cases" if need_run
                   else "review_findings" if pending else "none")

    return RequirementQueueOut(
        items=[
            RequirementQueueItem(
                id=item.requirement.external_id,
                title=item.requirement.title,
                priority=item.priority,
                reason=item.reason,
                updated_at=item.requirement.updated_at,
                case_count=item.case_count,
                last_status=item.last_status,
                last_run_at=item.last_run_at,
                node_count=item.node_count,
                mapped_nodes=item.mapped_nodes,
                verified_nodes=item.verified_nodes,
                unverified_nodes=item.unverified_nodes,
                next_action=item.next_action,
                uncovered_nodes=item.node_count - item.mapped_nodes,
                chars=len(md := (item.requirement.content_md or "")),
                lines=len(md.splitlines()),
                headings=sum(1 for line in md.splitlines() if line.lstrip().startswith("#")),
            )
            for item in page
        ],
        total=len(ordered),
        next_offset=next_offset,
        next_action=next_action,
        pending_findings=pending,
        need_cases=need_cases,
        need_run=need_run,
        verified=verified,
    )
