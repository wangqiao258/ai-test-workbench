"""需求 / OpenAPI 的查询视图组装，供查询路由与写入路由复用。"""

from collections import defaultdict
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.db.models.asset import (
    CaseOperationMarker,
    CaseScenarioMarker,
    OpenApiDoc,
    Operation,
    Requirement,
)
from app.db.models.case import CaseRequirementMarker, TestCase
from app.schemas.query import (
    OpenApiDocOut,
    OperationOut,
    OperationSummaryListOut,
    OperationSummaryOut,
    RequirementOut,
    RequirementSectionOut,
)
from app.services.requirement_doc import RequirementDoc, ScenarioCompiler

STATUS_RANK = {"error": 4, "failed": 3, "skipped": 2, "passed": 1}


def requirement_operation_map(db: Session, project_id: UUID) -> dict[str, list[str]]:
    """需求 -> 接口的关联由用例建立：需求与接口不预先绑定，测过才知道。"""
    mapping: dict[str, set[str]] = defaultdict(set)
    rows = db.execute(
        select(
            CaseRequirementMarker.requirement_external_id,
            CaseOperationMarker.operation_external_id,
        )
        .join(CaseOperationMarker, CaseOperationMarker.case_id == CaseRequirementMarker.case_id)
        .where(
            CaseRequirementMarker.project_id == project_id,
            CaseOperationMarker.project_id == project_id,
        )
        .distinct()
    ).all()
    for requirement_id, operation_id in rows:
        mapping[requirement_id].add(operation_id)
    return {key: sorted(value) for key, value in mapping.items()}


def operation_requirement_map(db: Session, project_id: UUID) -> dict[str, list[str]]:
    """由已测用例反推接口对应的需求，供接口视图展示追溯关系。"""
    mapping: dict[str, set[str]] = defaultdict(set)
    for requirement_id, operation_ids in requirement_operation_map(db, project_id).items():
        for operation_id in operation_ids:
            mapping[operation_id].add(requirement_id)
    return {key: sorted(value) for key, value in mapping.items()}


def _section_rows(
    db: Session, project_id: UUID, requirement_id: str
) -> dict[str, dict]:
    rows = db.execute(
        select(CaseRequirementMarker.section_key, TestCase.id, TestCase.last_status, TestCase.last_run_at)
        .join(TestCase, TestCase.id == CaseRequirementMarker.case_id)
        .where(
            CaseRequirementMarker.project_id == project_id,
            CaseRequirementMarker.requirement_external_id == requirement_id,
            CaseRequirementMarker.section_key != "",
        )
    ).all()
    stats: dict[str, dict] = defaultdict(
        lambda: {"cases": set(), "worst": None, "last": None}
    )
    for key, case_id, status, last_run_at in rows:
        bucket = stats[key]
        bucket["cases"].add(case_id)
        if status and STATUS_RANK.get(status, 0) > STATUS_RANK.get(bucket["worst"], 0):
            bucket["worst"] = status
        if last_run_at and (bucket["last"] is None or last_run_at > bucket["last"]):
            bucket["last"] = last_run_at
    return stats


def _section_outs(
    doc: RequirementDoc, stats: dict[str, dict]
) -> list[RequirementSectionOut]:
    covered = set(stats)
    for node in doc.nodes:
        if node.key in covered:
            covered.update(
                parent.key
                for parent in doc.nodes
                if parent.start <= node.start and node.end <= parent.end
            )
    items = [
        RequirementSectionOut(
            key=node.key,
            title=node.title,
            level=node.level,
            path=list(node.path),
            start=node.start,
            end=node.end,
            chars=node.chars,
            leaf=node.leaf,
            case_count=len(stats.get(node.key, {}).get("cases", set())),
            last_status=stats.get(node.key, {}).get("worst"),
            covered=node.key in covered,
        )
        for node in doc.nodes
    ]
    return items


def aggregate_cells(
    drafts: list, rows: list, declared: dict, current_hash: str, requirement_updated_at,
) -> list[tuple[dict, dict[str, list[str]]]]:
    """把某章节的用例归到「场景 × 手段」格子，返回 [(各手段计数, 推断提示)]。

    **只有 case_scenario_marker 声明过的 (scenario, method) 才计入 total/verified。**
    未声明的用例走 name/tags/framework 推断，只进 inferred 提示，不影响格子状态：
    推断一旦计入 verified，猜错的格子会被刷绿而永久停止派单，属于不可逆的沉默失败。

    每个格子同时记录已占用的变体集合——派单据此只推未覆盖的变体，
    而不是笼统地"再补 N 条"，避免 AI 反复产出同一变体的近义用例。
    """
    key_index = {draft.key: index for index, draft in enumerate(drafts)}
    grouped = [
        defaultdict(lambda: {"total": 0, "verified": 0, "cases": [], "variants": []})
        for _ in drafts
    ]
    hints: list[dict[str, list[str]]] = [defaultdict(list) for _ in drafts]
    for row in rows:
        _section_key, section_hash, case_id, nodeid, name, tags, status, last_run_at, framework = row
        verified = (
            status == "passed" and section_hash == current_hash
            and last_run_at is not None and last_run_at >= requirement_updated_at
        )
        explicit = [
            (key_index[key], method, variant)
            for key, method, variant in declared.get(case_id, ())
            if key in key_index
        ]
        if explicit:
            for index, method, variant in explicit:
                bucket = grouped[index][method]
                bucket["total"] += 1
                bucket["cases"].append(nodeid)
                bucket["verified"] += int(verified)
                if variant and variant not in bucket["variants"]:
                    bucket["variants"].append(variant)
            continue
        index = ScenarioCompiler.best_index(name or "", tags or [], drafts)
        method = ScenarioCompiler.method_for_case(name or "", tags or [], framework or "")
        hints[index][method].append(nodeid)
    return list(zip(grouped, hints, strict=True))


def scenario_matrix(
    db: Session, project_id: UUID, requirement: Requirement, doc: RequirementDoc
) -> list[dict]:
    rows = db.execute(
        select(
            CaseRequirementMarker.section_key, CaseRequirementMarker.section_hash,
            TestCase.id, TestCase.nodeid, TestCase.name, TestCase.tags,
            TestCase.last_status, TestCase.last_run_at, TestCase.framework,
        )
        .join(TestCase, TestCase.id == CaseRequirementMarker.case_id)
        .where(
            CaseRequirementMarker.project_id == project_id,
            CaseRequirementMarker.requirement_external_id == requirement.external_id,
            TestCase.archived_at.is_(None),
        )
    ).all()
    declared: dict[UUID, list[tuple[str, str, str]]] = defaultdict(list)
    for case_id, scenario_key, method, variant in db.execute(
        select(
            CaseScenarioMarker.case_id,
            CaseScenarioMarker.scenario_key,
            CaseScenarioMarker.method,
            CaseScenarioMarker.variant_key,
        ).where(CaseScenarioMarker.project_id == project_id)
    ).all():
        declared[case_id].append((scenario_key, method, variant))
    by_section: dict[str, list] = defaultdict(list)
    for row in rows:
        by_section[row[0]].append(row)
    kind = requirement.kind or "business"
    scenarios: list[dict] = []
    for node in doc.leaves():
        drafts = ScenarioCompiler.compile(node.key, node.title, doc.section_text(node), kind)
        current_hash = doc.section_hash(node)
        for draft, (counts, inferred) in zip(
            drafts,
            aggregate_cells(
                drafts, by_section.get(node.key, []), declared, current_hash,
                requirement.updated_at,
            ),
            strict=True,
        ):
            methods = []
            for spec in draft.methods:
                bucket = counts.get(
                    spec["method"], {"total": 0, "verified": 0, "cases": [], "variants": []})
                verified, minimum = bucket["verified"], spec["minCases"]
                covered = set(bucket["variants"])
                missing = [
                    item for item in spec["variants"] if item["key"] not in covered
                ]
                methods.append({
                    **spec, "totalCases": bucket["total"], "verifiedCases": verified,
                    "caseNodeids": bucket["cases"],
                    "inferredCases": inferred.get(spec["method"], []),
                    "coveredVariants": sorted(covered),
                    "missingVariants": missing,
                    "status": (
                        "verified" if verified >= minimum
                        else "partial" if bucket["total"] else "uncovered"
                    ),
                })
            known = {item["method"] for item in methods}
            for method, nodeids in inferred.items():
                if method not in known:
                    methods.append({
                        "method": method, "required": False, "minCases": 0,
                        "maxCases": 0, "totalCases": 0, "verifiedCases": 0,
                        "caseNodeids": [], "inferredCases": nodeids,
                        "coveredVariants": [], "missingVariants": [],
                        "status": "uncovered",
                    })
            required = [item for item in methods if item["required"]]
            status = (
                "uncovered" if required and all(item["status"] == "uncovered" for item in required)
                else "partial" if any(item["status"] != "verified" for item in required)
                else "verified"
            )
            scenarios.append({
                "key": draft.key, "title": draft.title, "given": draft.given,
                "when": draft.when, "then": draft.then, "businessRule": draft.business_rule,
                "sectionKey": node.key, "sectionTitle": node.title,
                "sectionHash": current_hash,
                "status": status, "methods": methods,
            })
    return scenarios


def requirement_out(
    requirement: Requirement,
    tested_operation_map: dict[str, list[str]],
    with_content: bool = True,
) -> RequirementOut:
    operation_ids = set(tested_operation_map.get(requirement.external_id, []))
    return RequirementOut(
        id=requirement.external_id,
        kind=requirement.kind or "business",
        title=requirement.title,
        updated_at=requirement.updated_at,
        content_md=requirement.content_md if with_content else "",
        operation_ids=sorted(operation_ids),
    )


def operation_out(
    operation: Operation,
    doc: OpenApiDoc,
    tested_requirement_map: dict[str, list[str]],
) -> OperationOut:
    requirement_ids = set(tested_requirement_map.get(operation.external_id, []))
    return OperationOut(
        id=operation.external_id,
        doc_id=doc.external_id,
        method=operation.method,
        path=operation.path,
        summary=operation.summary,
        tag=operation.tag,
        description=operation.description,
        params=operation.params,
        request_body=operation.request_body,
        responses=operation.responses,
        requirement_ids=sorted(requirement_ids),
    )


def requirement_outs(
    db: Session, project_id: UUID, *, with_content: bool = True
) -> list[RequirementOut]:
    requirements = list(db.scalars(
        select(Requirement).where(Requirement.project_id == project_id)
        .order_by(Requirement.updated_at.desc(), Requirement.external_id)
    ))
    tested_operation_map = requirement_operation_map(db, project_id)
    results = [requirement_out(item, tested_operation_map, with_content) for item in requirements]
    for item, result in zip(requirements, results, strict=True):
        result.sections = _section_outs(RequirementDoc(item.content_md or ""),
                                        _section_rows(db, project_id, item.external_id))
    return results


def requirement_out_one(
    db: Session,
    project_id: UUID,
    requirement: Requirement,
    *,
    with_content: bool = True,
) -> RequirementOut:
    result = requirement_out(
        requirement,
        requirement_operation_map(db, project_id),
        with_content,
    )
    if with_content:
        doc = RequirementDoc(requirement.content_md or "")
        result.sections = _section_outs(doc, _section_rows(db, project_id, requirement.external_id))
        result.scenarios = scenario_matrix(db, project_id, requirement, doc)
    return result


def openapi_doc_outs(db: Session, project_id: UUID) -> list[OpenApiDocOut]:
    docs = list(
        db.scalars(
            select(OpenApiDoc)
            .where(OpenApiDoc.project_id == project_id)
            .order_by(OpenApiDoc.updated_at.desc(), OpenApiDoc.external_id)
        )
    )
    operations = list(
        db.scalars(select(Operation).where(Operation.project_id == project_id))
    )
    tested_requirement_map = operation_requirement_map(db, project_id)
    by_doc: dict[UUID, list[Operation]] = defaultdict(list)
    for operation in operations:
        by_doc[operation.doc_id].append(operation)
    return [
        OpenApiDocOut(
            id=doc.external_id,
            title=doc.title,
            version=doc.version,
            base_url=doc.base_url,
            updated_at=doc.updated_at,
            description=doc.description,
            operations=[
                operation_out(item, doc, tested_requirement_map)
                for item in by_doc[doc.id]
            ],
        )
        for doc in docs
    ]


def operation_out_one(
    db: Session, project_id: UUID, operation: Operation
) -> OperationOut:
    doc = db.get(OpenApiDoc, operation.doc_id)
    return operation_out(operation, doc, operation_requirement_map(db, project_id))


def openapi_doc_out_one(db: Session, project_id: UUID, doc: OpenApiDoc) -> OpenApiDocOut:
    operations = list(db.scalars(select(Operation).where(Operation.doc_id == doc.id)))
    tested_requirement_map = operation_requirement_map(db, project_id)
    return OpenApiDocOut(
        id=doc.external_id,
        title=doc.title,
        version=doc.version,
        base_url=doc.base_url,
        updated_at=doc.updated_at,
        description=doc.description,
        operations=[
            operation_out(item, doc, tested_requirement_map)
            for item in operations
        ],
    )


def _operation_summary(item: Operation, doc_id: str) -> OperationSummaryOut:
    params = item.params or []
    body = item.request_body or []
    statuses = sorted(
        {
            response.get("status")
            for response in (item.responses or [])
            if isinstance(response.get("status"), int)
        }
    )
    return OperationSummaryOut(
        id=item.external_id,
        doc_id=doc_id,
        method=item.method,
        path=item.path,
        summary=item.summary,
        tag=item.tag,
        description_preview=" ".join((item.description or "").split())[:200],
        required_params=[
            {
                "name": param.get("name", ""),
                "in": param.get("in", ""),
                "type": param.get("type", ""),
            }
            for param in params
            if param.get("required")
        ],
        optional_param_count=sum(1 for param in params if not param.get("required")),
        request_body_fields=[
            {
                "name": field.get("name", ""),
                "type": field.get("type", ""),
                "required": bool(field.get("required")),
            }
            for field in body[:10]
        ],
        request_body_field_count=len(body),
        response_statuses=statuses,
    )


def operations_page(
    db: Session,
    project_id: UUID,
    *,
    tag: str | None = None,
    q: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> OperationSummaryListOut:
    conditions = [Operation.project_id == project_id]
    if tag:
        conditions.append(Operation.tag == tag)
    if q:
        like = f"%{q}%"
        conditions.append(
            or_(
                Operation.path.ilike(like),
                Operation.summary.ilike(like),
                Operation.external_id.ilike(like),
            )
        )

    total = db.scalar(select(func.count(Operation.id)).where(*conditions)) or 0
    doc_ids = dict(
        db.execute(
            select(OpenApiDoc.id, OpenApiDoc.external_id).where(
                OpenApiDoc.project_id == project_id
            )
        ).all()
    )
    rows = db.scalars(
        select(Operation)
        .where(*conditions)
        .order_by(Operation.tag, Operation.path, Operation.external_id)
        .offset(offset)
        .limit(limit)
    ).all()
    next_offset = offset + limit if offset + limit < total else None
    return OperationSummaryListOut(
        items=[
            _operation_summary(item, doc_ids.get(item.doc_id, str(item.doc_id)))
            for item in rows
        ],
        total=total,
        next_offset=next_offset,
    )
