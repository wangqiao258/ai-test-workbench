"""用例查询视图与归档操作，路由只负责参数适配。"""

from collections import defaultdict
from typing import Literal
from uuid import UUID

from sqlalchemy import Text, cast, or_, select
from sqlalchemy.orm import Session

from app.core.errors import ApiError
from app.core.pagination import paginate
from app.core.time import utcnow
from app.db.models.asset import CaseOperationMarker
from app.db.models.case import CaseRequirementMarker, TestCase
from app.schemas.query import (
    CaseArchiveOut,
    CaseListOut,
    CaseOut,
    RequirementRefOut,
)
from app.services.specs import relative_spec_path

RunStatus = Literal["passed", "failed", "skipped", "error"]
# 三个时间字段语义不同，排序必须分开：created=录入时间（服务器），
# seen=最近上报（服务器），recent=最近运行（客户端 run.started_at，可能超前于服务器时钟）。
CaseSort = Literal["default", "recent", "created", "seen"]
CaseOrder = Literal["asc", "desc"]
_SORTS = {
    "created": (TestCase.first_seen_at, TestCase.nodeid),
    "seen": (TestCase.last_seen_at, TestCase.nodeid),
    "recent": (TestCase.last_run_at, TestCase.file, TestCase.nodeid),
    "default": (TestCase.file, TestCase.nodeid),
}


def cases_page(
    db: Session,
    project_id: UUID,
    *,
    q: str | None = None,
    status: RunStatus | None = None,
    requirement: str | None = None,
    operation: str | None = None,
    framework: str | None = None,
    nodeid: str | None = None,
    include_archived: bool = False,
    sort: CaseSort = "default",
    order: CaseOrder = "desc",
    page: int = 1,
    page_size: int = 20,
) -> CaseListOut:
    conditions = [TestCase.project_id == project_id]
    if not include_archived:
        conditions.append(TestCase.archived_at.is_(None))
    if q and q.strip():
        pattern = f"%{q.strip()}%"
        conditions.append(or_(
            TestCase.nodeid.ilike(pattern), TestCase.name.ilike(pattern), TestCase.file.ilike(pattern),
            cast(TestCase.tags, Text).ilike(pattern)))
    if status is not None:
        conditions.append(TestCase.last_status == status)
    for model, external_id, value in (
        (CaseRequirementMarker, CaseRequirementMarker.requirement_external_id, requirement),
        (CaseOperationMarker, CaseOperationMarker.operation_external_id, operation),
    ):
        if value:
            conditions.append(TestCase.id.in_(select(model.case_id).where(
                model.project_id == project_id, external_id == value)))
    if framework:
        conditions.append(TestCase.framework == framework)
    if nodeid:
        conditions.append(TestCase.nodeid == nodeid)

    primary, *rest = _SORTS[sort]
    column = getattr(primary, order)()
    order_by = ((column.nulls_last() if sort == "recent" else column), *rest)
    cases, total = paginate(db, TestCase, conditions, order_by, page, page_size)

    case_ids = [case.id for case in cases]
    requirement_map: dict[UUID, list[str]] = defaultdict(list)
    ref_map: dict[UUID, list[RequirementRefOut]] = defaultdict(list)
    operation_map: dict[UUID, list[str]] = defaultdict(list)
    if case_ids:
        for case_id, external_id, section_key, section_title, section_path in db.execute(
            select(
                CaseRequirementMarker.case_id,
                CaseRequirementMarker.requirement_external_id,
                CaseRequirementMarker.section_key,
                CaseRequirementMarker.section_title,
                CaseRequirementMarker.section_path,
            ).where(CaseRequirementMarker.case_id.in_(case_ids))
        ).all():
            requirement_map[case_id].append(external_id)
            ref_map[case_id].append(
                RequirementRefOut(
                    id=external_id,
                    section_key=section_key,
                    section_title=section_title,
                    section_path=section_path or [],
                )
            )
        for case_id, external_id in db.execute(
            select(
                CaseOperationMarker.case_id,
                CaseOperationMarker.operation_external_id,
            ).where(CaseOperationMarker.case_id.in_(case_ids))
        ).all():
            operation_map[case_id].append(external_id)

    return CaseListOut(
        items=[
            CaseOut(
                nodeid=case.nodeid,
                fingerprint=case.fingerprint or "",
                name=case.name,
                file=case.file,
                spec_path=(
                    relative.as_posix()
                    if (relative := relative_spec_path(project_id, case.file))
                    else None
                ),
                framework=case.framework,
                scope=case.scope or "section",
                tags=case.tags,
                requirement_ids=sorted(set(requirement_map[case.id])),
                requirement_refs=ref_map[case.id],
                operation_ids=sorted(operation_map[case.id]),
                last_run_id=case.last_run_id,
                last_status=case.last_status,
                last_duration_ms=case.last_duration_ms,
                last_run_at=case.last_run_at,
                first_seen_at=case.first_seen_at,
                last_seen_at=case.last_seen_at,
                archived_at=case.archived_at,
            )
            for case in cases
        ],
        page=page,
        page_size=page_size,
        total=total,
    )


def set_case_archived(
    db: Session,
    project_id: UUID,
    nodeid: str,
    archived: bool,
) -> CaseArchiveOut:
    test_case = db.scalar(
        select(TestCase).where(
            TestCase.project_id == project_id, TestCase.nodeid == nodeid
        )
    )
    if test_case is None:
        raise ApiError(404, "case_not_found", "用例不存在")
    test_case.archived_at = utcnow() if archived else None
    return CaseArchiveOut(nodeid=test_case.nodeid, archived=archived)
