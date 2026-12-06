import re
import uuid
from collections import defaultdict

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.errors import ApiError
from app.db.models.asset import CaseOperationMarker, Operation, Requirement
from app.db.models.case import CaseRequirementMarker, TestCase
from app.db.models.run import Exchange, RunCase
from app.services.requirement_doc import RequirementDoc

_PLACEHOLDER = re.compile(r"(\{[^}]+\})")


def compile_path(template: str) -> re.Pattern[str]:
    """把 OpenAPI 路径模板编译成匹配实际请求路径的正则，例如 /v1/orders/{id}。"""
    parts = _PLACEHOLDER.split(template)
    regex = "".join(
        "[^/]+" if part.startswith("{") and part.endswith("}") else re.escape(part)
        for part in parts
    )
    return re.compile(rf"^{regex}$")


def rebuild_case_operation_markers(
    db: Session, project_id: uuid.UUID, case_ids: list[uuid.UUID] | None = None
) -> int:
    """按用例最近一次运行的实际请求 method + path 重建 operation 关联。"""
    operations = list(db.scalars(select(Operation).where(Operation.project_id == project_id)))
    compiled = [
        (
            operation.external_id,
            operation.method.upper(),
            compile_path(operation.path),
            operation.path.count("{"),
        )
        for operation in operations
    ]

    stmt = select(TestCase).where(TestCase.project_id == project_id)
    if case_ids is not None:
        stmt = stmt.where(TestCase.id.in_(case_ids))
    cases = list(db.scalars(stmt))
    if not cases:
        return 0

    db.execute(
        delete(CaseOperationMarker).where(
            CaseOperationMarker.case_id.in_([case.id for case in cases]),
            CaseOperationMarker.source == "auto",
        )
    )

    latest_run = {case.id: case.last_run_id for case in cases if case.last_run_id is not None}
    paths_by_case: dict[uuid.UUID, set[tuple[str, str]]] = defaultdict(set)
    if latest_run:
        rows = db.execute(
            select(RunCase.case_id, RunCase.run_id, Exchange.method, Exchange.path_norm)
            .join(Exchange, Exchange.run_case_id == RunCase.id)
            .where(RunCase.run_id.in_(set(latest_run.values())))
        ).all()
        for case_id, run_id, method, path in rows:
            if latest_run.get(case_id) == run_id:
                paths_by_case[case_id].add((method.upper(), path))

    marker_count = 0
    for case_id, exchanges in paths_by_case.items():
        matched: set[str] = set()
        for method, path in exchanges:
            hits = [
                (specificity, external_id)
                for external_id, operation_method, pattern, specificity in compiled
                if method == operation_method and pattern.fullmatch(path)
            ]
            if not hits:
                continue
            best = min(hits)[0]
            winners = {external_id for specificity, external_id in hits if specificity == best}
            if len(winners) == 1:
                matched.update(winners)
        for external_id in sorted(matched):
            db.add(
                CaseOperationMarker(
                    project_id=project_id,
                    case_id=case_id,
                    operation_external_id=external_id,
                    source="auto",
                )
            )
            marker_count += 1
    db.flush()
    return marker_count


def replace_requirement_markers(
    db: Session,
    project_id: uuid.UUID,
    case_id: uuid.UUID,
    requirements: list[str],
    scope: str = "",
) -> int:
    """用用例上的 requirement refs 覆盖 marker 关联；保留人工关联。"""
    wanted: list[tuple[str, str]] = []
    for item in requirements:
        doc_id, key = RequirementDoc.split_ref(item)
        if doc_id and (doc_id, key) not in wanted:
            wanted.append((doc_id, key))
    doc_ids = {doc_id for doc_id, _ in wanted}
    loaded = {
        item.external_id: item
        for item in db.scalars(
            select(Requirement).where(
                Requirement.project_id == project_id,
                Requirement.external_id.in_(doc_ids),
            )
        )
    } if doc_ids else {}
    docs = {key: RequirementDoc(item.content_md or "") for key, item in loaded.items()}
    if scope == "risk" and not any(
            key and (item := loaded.get(doc_id)) and item.kind == "risk" for doc_id, key in wanted):
        raise ApiError(422, "risk_section_required", "scope=risk 必须关联 kind=risk 的需求章节")
    existing = {
        (marker.requirement_external_id, marker.section_key): marker
        for marker in db.scalars(
            select(CaseRequirementMarker).where(CaseRequirementMarker.case_id == case_id)
        )
    }
    wanted_set = set(wanted)
    for doc_id, key in wanted:
        doc = docs.get(doc_id)
        node = doc.by_key.get(key) if doc is not None and key else None
        if key and doc is not None and node is None:
            raise ApiError(422, "unknown_section", f"需求 {doc_id} 没有章节 {key}")
        digest = doc.section_hash(node) if doc is not None and node is not None else ""
        marker = existing.get((doc_id, key))
        if marker is None:
            db.add(
                CaseRequirementMarker(
                    project_id=project_id,
                    case_id=case_id,
                    requirement_external_id=doc_id,
                    section_key=key,
                    section_hash=digest,
                    section_title=node.title if node else "",
                    section_path=list(node.path) if node else [],
                    line_start=node.start if node else None,
                    line_end=node.end if node else None,
                    source="marker",
                )
            )
        elif marker.source == "marker":
            marker.section_hash = digest
    for pair, marker in existing.items():
        if marker.source == "marker" and pair not in wanted_set:
            db.delete(marker)
    return len(wanted)
