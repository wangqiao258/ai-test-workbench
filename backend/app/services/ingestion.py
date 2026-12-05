import hashlib
import json
import re
import unicodedata
import uuid
from datetime import datetime

from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from app.core.errors import ApiError
from app.core.frameworks import AD_HOC_FRAMEWORK
from app.core.time import utcnow
from app.db.models.analysis import Analysis, Finding
from app.db.models.case import TestCase
from app.db.models.project import Project
from app.db.models.run import Artifact, Exchange, Run, RunCase
from app.schemas.ingest import (
    AnalysisIn,
    AnalysisOut,
    CaseBase,
    CaseClaimOut,
    CaseIn,
    CatalogIn,
    CatalogOut,
    DuplicateCaseOut,
    ExchangeIn,
    RunIngestIn,
    RunIngestOut,
)
from app.services.har import normalized_path
from app.services.operations import (
    rebuild_case_operation_markers,
    replace_requirement_markers,
)
from app.services.review import reopen_defect_on_regression
from app.services.storage import LocalStorage

BODY_INLINE_LIMIT = 64 * 1024
_EVIDENCE_REQUIRED_TYPES = frozenset({"contract", "regression", "spec-mismatch"})


def _normalize_repo(value: str) -> str:
    """去掉协议、账号与 .git 后缀，并把 scp 写法的 host:path 归一为 host/path。"""
    text = re.sub(r"^[a-z0-9+.-]+://", "", (value or "").strip().lower()).split("@")[-1]
    return re.sub(r":(?!\d)", "/", text, count=1).removesuffix(".git").rstrip("/")
_REGRESSION_TYPES = frozenset({"regression", "duplicate"})
_NORMALIZE_RE = re.compile(r"[\W_]+", re.UNICODE)


def _normalize_case_text(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value or "").casefold()
    return _NORMALIZE_RE.sub("", normalized)


def _case_fingerprint(tags: list[str], name: str | None, nodeid: str) -> str:
    label = name or nodeid.rsplit("::", 1)[-1]
    normalized = _normalize_case_text(label) or _normalize_case_text(nodeid)
    tag_key = sorted({_normalize_case_text(tag) for tag in tags if tag})
    payload = json.dumps(
        {"name": normalized, "tags": tag_key},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _evidence_missing(exchange_index: int | None, indices: set[int]) -> bool:
    return not indices if exchange_index is None else exchange_index not in indices


def _strict_case_error(
    db: Session, project_id: uuid.UUID, case: CaseIn, fingerprint: str
) -> ApiError | None:
    if case.framework == AD_HOC_FRAMEWORK:
        return ApiError(422, "script_case_not_allowed", "严格策略不允许 script 用例，请先 catalog 登记并复用")
    registered = db.scalar(select(TestCase).where(
        TestCase.project_id == project_id, TestCase.nodeid == case.nodeid))
    if registered is not None:
        return None
    duplicate = db.scalar(select(TestCase).where(
        TestCase.project_id == project_id, TestCase.fingerprint == fingerprint))
    if duplicate is not None:
        return ApiError(409, "duplicate_case", f"用例已存在：{duplicate.nodeid}",
                        details={"existingNodeid": duplicate.nodeid})
    return ApiError(422, "case_not_registered", f"用例 {case.nodeid} 未登记，请先通过 catalog 登记")


def ingest_run(
    db: Session, project_id: uuid.UUID, payload: RunIngestIn, storage: LocalStorage
) -> RunIngestOut:
    project = db.get(Project, project_id)
    strict_cases = project is not None and project.case_policy == "strict"
    cases: list[CaseIn] = []
    rejected: list[dict] = []
    for index, case in enumerate(payload.cases):
        fingerprint = _case_fingerprint(case.tags, case.name, case.nodeid)
        error = _strict_case_error(db, project_id, case, fingerprint) if strict_cases else None
        if error is None:
            cases.append(case)
        else:
            rejected.append({"index": index, "nodeid": case.nodeid, "code": error.code,
                             "message": error.message, "details": error.details})
    if payload.validate_only:
        return RunIngestOut(run_id=uuid.UUID(int=0), external_id=payload.run.external_id,
                            case_count=len(cases), exchange_count=0, finding_count=0, rejected=rejected)
    run = db.scalar(
        select(Run).where(Run.project_id == project_id, Run.external_id == payload.run.external_id)
    )
    if run is None:
        run = Run(
            project_id=project_id,
            external_id=payload.run.external_id,
            started_at=payload.run.started_at,
            duration_ms=payload.run.duration_ms,
            branch=payload.run.branch,
            commit_sha=payload.run.commit,
            environment=payload.run.environment,
            stats={},
        )
        db.add(run)
    else:
        run.started_at = payload.run.started_at
        run.duration_ms = payload.run.duration_ms
        run.branch = payload.run.branch
        run.commit_sha = payload.run.commit
        run.environment = payload.run.environment
    db.flush()

    stats = {"total": 0, "passed": 0, "failed": 0, "skipped": 0, "error": 0}
    exchange_count = 0
    duplicate_case_count = 0
    seen_nodeids: list[str] = []
    affected_case_ids: list[uuid.UUID] = []

    for case in cases:
        ad_hoc = case.framework == AD_HOC_FRAMEWORK
        fingerprint = _case_fingerprint(case.tags, case.name, case.nodeid)
        test_case = None if ad_hoc else _upsert_test_case(db, project_id, case, run)
        if test_case is not None:
            if test_case.nodeid != case.nodeid:
                duplicate_case_count += 1
            if case.framework:
                test_case.framework = case.framework
            affected_case_ids.append(test_case.id)
        run_case = db.scalar(select(RunCase).where(RunCase.run_id == run.id, RunCase.nodeid == case.nodeid))
        if run_case is None:
            run_case = RunCase(run_id=run.id, project_id=project_id, nodeid=case.nodeid)
            db.add(run_case)
        run_case.case_id = test_case.id if test_case is not None else None
        run_case.fingerprint = fingerprint
        run_case.status = case.status
        run_case.duration_ms = case.duration_ms
        run_case.error_text = case.error
        run_case.logs = case.logs
        db.flush()

        if test_case is not None:
            replace_requirement_markers(db, project_id, test_case.id, case.requirements)
            db.flush()
        exchange_count += replace_exchanges(db, storage, project_id, run.id, run_case.id, case.exchanges)

        seen_nodeids.append(case.nodeid)
        stats["total"] += 1
        stats[case.status] += 1

    if seen_nodeids:
        db.execute(delete(RunCase).where(RunCase.run_id == run.id, RunCase.nodeid.notin_(seen_nodeids)))
    else:
        db.execute(delete(RunCase).where(RunCase.run_id == run.id))

    rebuild_case_operation_markers(db, project_id, affected_case_ids)

    run.stats = stats
    if payload.analysis is not None:
        finding_count = _upsert_analysis(db, project_id, run, payload.analysis)
    else:
        finding_count = 0
    run.updated_at = utcnow()
    db.flush()

    return RunIngestOut(
        run_id=run.id, external_id=run.external_id, case_count=len(cases),
        exchange_count=exchange_count, finding_count=finding_count,
        duplicate_case_count=duplicate_case_count, rejected=rejected,
    )


def ingest_analysis(
    db: Session, project_id: uuid.UUID, run: Run, payload: AnalysisIn
) -> AnalysisOut:
    finding_count = _upsert_analysis(db, project_id, run, payload)
    db.flush()
    return AnalysisOut(run_id=run.id, finding_count=finding_count)


def _upsert_case(
    db: Session, project_id: uuid.UUID, case: CaseBase, now: datetime
) -> TestCase:
    fingerprint = _case_fingerprint(case.tags, case.name, case.nodeid)
    test_case = db.scalar(select(TestCase).where(
        TestCase.project_id == project_id, TestCase.nodeid == case.nodeid))
    if test_case is None:
        test_case = db.scalar(select(TestCase).where(
            TestCase.project_id == project_id, TestCase.fingerprint == fingerprint,
            TestCase.nodeid != case.nodeid).order_by(TestCase.first_seen_at))
    if test_case is None:
        test_case = TestCase(
            project_id=project_id, nodeid=case.nodeid, fingerprint=fingerprint,
            file=case.file or case.nodeid.split("::", 1)[0],
            name=case.name or case.nodeid.split("::")[-1], tags=case.tags,
            first_seen_at=now, last_seen_at=now,
        )
        db.add(test_case)
        db.flush()
    else:
        if test_case.nodeid == case.nodeid:
            test_case.file = case.file or test_case.file
            test_case.name = case.name or test_case.name
            test_case.tags = case.tags
        test_case.fingerprint = fingerprint
        test_case.last_seen_at = now
    return test_case


def upsert_catalog(db: Session, project_id: uuid.UUID, payload: CatalogIn) -> CatalogOut:
    if payload.mode == "claim":
        claims: list[CaseClaimOut] = []
        planned: dict[str, str] = {}
        for case in payload.cases:
            fingerprint = _case_fingerprint(case.tags, case.name, case.nodeid)
            existing = db.scalar(
                select(TestCase).where(
                    TestCase.project_id == project_id,
                    or_(TestCase.nodeid == case.nodeid, TestCase.fingerprint == fingerprint),
                )
            )
            if existing is not None:
                match = "nodeid" if existing.nodeid == case.nodeid else "fingerprint"
                existing_nodeid = existing.nodeid
                planned.setdefault(fingerprint, existing.nodeid)
            elif fingerprint in planned:
                match, existing_nodeid = "batch", planned[fingerprint]
            else:
                match, existing_nodeid = "none", None
                planned[fingerprint] = case.nodeid
            claims.append(CaseClaimOut(action="reuse" if existing_nodeid else "new",
                                       existing_nodeid=existing_nodeid, match=match))
        return CatalogOut(case_count=len(payload.cases), marker_count=0, claims=claims)

    now = utcnow()
    marker_count = 0
    affected_case_ids: list[uuid.UUID] = []
    duplicates: list[DuplicateCaseOut] = []
    source = payload.source
    if source is None or not (source.repo and source.ref and source.commit):
        raise ApiError(422, "catalog_source_required", "catalog 登记必须提供 source(repo/ref/commit)")
    project = db.get(Project, project_id)
    expected = _normalize_repo(project.test_repo_url if project else "")
    if not expected:
        raise ApiError(422, "test_repo_not_configured", "项目未配置测试仓库，请先在项目设置填写")
    if _normalize_repo(source.repo) != expected:
        raise ApiError(422, "catalog_source_mismatch", "source.repo 与项目设置的测试仓库不一致")
    for case in payload.cases:
        test_case = _upsert_case(db, project_id, case, now)
        if test_case.nodeid != case.nodeid:
            duplicates.append(DuplicateCaseOut(
                nodeid=case.nodeid, existing_nodeid=test_case.nodeid,
                fingerprint=test_case.fingerprint or "",
            ))
        else:
            conflict = db.scalar(select(TestCase).where(
                TestCase.project_id == project_id,
                TestCase.fingerprint == (test_case.fingerprint or ""),
                TestCase.id != test_case.id,
            ).order_by(TestCase.first_seen_at))
            if conflict is not None:
                duplicates.append(DuplicateCaseOut(
                    nodeid=case.nodeid, existing_nodeid=conflict.nodeid,
                    fingerprint=test_case.fingerprint or "",
                ))
            test_case.framework = case.framework
            test_case.metadata_source = "catalog"
            if source is not None:
                test_case.source_repo = source.repo
                test_case.source_ref = source.ref
                test_case.source_commit = source.commit
        affected_case_ids.append(test_case.id)
        marker_count += replace_requirement_markers(
            db, project_id, test_case.id, case.requirements
        )
        db.flush()
    rebuild_case_operation_markers(db, project_id, affected_case_ids)
    return CatalogOut(
        case_count=len(payload.cases),
        marker_count=marker_count,
        duplicate_count=len(duplicates),
        duplicates=duplicates,
    )


def _upsert_test_case(
    db: Session, project_id: uuid.UUID, case: CaseIn, run: Run
) -> TestCase:
    test_case = _upsert_case(db, project_id, case, utcnow())

    if test_case.last_run_at is None or run.started_at >= test_case.last_run_at:
        test_case.last_run_id = run.id
        test_case.last_status = case.status
        test_case.last_duration_ms = case.duration_ms
        test_case.last_run_at = run.started_at
    return test_case


def replace_exchanges(
    db: Session,
    storage: LocalStorage,
    project_id: uuid.UUID,
    run_id: uuid.UUID,
    run_case_id: uuid.UUID,
    exchanges: list[ExchangeIn],
) -> int:
    db.execute(delete(Exchange).where(Exchange.run_case_id == run_case_id))
    for exchange in exchanges:
        request_body, request_body_artifact_id = _store_body(
            db, storage, project_id, run_id, run_case_id, exchange.index, "request", exchange.request.body
        )
        response_body, response_body_artifact_id = _store_body(
            db,
            storage,
            project_id,
            run_id,
            run_case_id,
            exchange.index,
            "response",
            exchange.response.body,
        )
        db.add(
            Exchange(
                run_id=run_id,
                run_case_id=run_case_id,
                exchange_index=exchange.index,
                method=exchange.method.upper(),
                url=exchange.url,
                path_norm=normalized_path(exchange.url)[:512],
                status_code=exchange.status,
                elapsed_ms=exchange.elapsed_ms,
                request_headers=[header.model_dump() for header in exchange.request.headers],
                request_body=request_body,
                request_body_artifact_id=request_body_artifact_id,
                response_headers=[header.model_dump() for header in exchange.response.headers],
                response_body=response_body,
                response_body_artifact_id=response_body_artifact_id,
                error_text=exchange.error,
            )
        )
    db.flush()
    return len(exchanges)


def _store_body(
    db: Session,
    storage: LocalStorage,
    project_id: uuid.UUID,
    run_id: uuid.UUID,
    run_case_id: uuid.UUID,
    index: int,
    side: str,
    body: str | None,
) -> tuple[str | None, uuid.UUID | None]:
    if body is None:
        return None, None
    encoded = body.encode("utf-8")
    if len(encoded) <= BODY_INLINE_LIMIT:
        return body, None
    filename = f"{index}-{side}.txt"
    key, size, sha256 = storage.save(
        project_id, run_id, filename, encoded, content_type="text/plain"
    )
    artifact = Artifact(
        project_id=project_id,
        run_id=run_id,
        run_case_id=run_case_id,
        kind="body",
        storage_key=key,
        filename=filename,
        content_type="text/plain",
        size_bytes=size,
        sha256=sha256,
    )
    db.add(artifact)
    db.flush()
    return None, artifact.id


def _upsert_analysis(
    db: Session, project_id: uuid.UUID, run: Run, payload: AnalysisIn
) -> int:
    analysis = db.scalar(select(Analysis).where(Analysis.run_id == run.id))
    if analysis is None:
        analysis = Analysis(
            project_id=project_id,
            run_id=run.id,
            analyzer=payload.analyzer,
            model=payload.model,
            generated_at=payload.generated_at,
            summary=payload.summary,
            payload={},
        )
        db.add(analysis)
    else:
        analysis.analyzer = payload.analyzer
        analysis.model = payload.model
        analysis.generated_at = payload.generated_at
        analysis.summary = payload.summary
    analysis.payload = payload.model_dump(mode="json")

    seen: set[str] = set()
    for item in payload.findings:
        seen.add(item.external_id)
        run_case = db.scalar(select(RunCase).where(RunCase.run_id == run.id, RunCase.nodeid == item.nodeid))
        if run_case is None:
            raise ApiError(
                422,
                "unknown_nodeid",
                f"finding {item.external_id} 引用了不存在的 nodeid",
                details={"finding": item.external_id, "nodeid": item.nodeid},
            )
        finding = db.scalar(
            select(Finding).where(
                Finding.project_id == project_id, Finding.external_id == item.external_id
            )
        )
        related = None
        root = None
        if item.related_finding_id:
            if item.type not in _REGRESSION_TYPES:
                raise ApiError(
                    422,
                    "relation_not_allowed",
                    f"finding {item.external_id} 的类型 {item.type} 不能关联既有发现",
                )
            if item.related_finding_id == item.external_id:
                raise ApiError(
                    422,
                    "invalid_related_finding",
                    f"finding {item.external_id} 不能关联自身",
                )
            related = db.scalar(
                select(Finding).where(
                    Finding.project_id == project_id,
                    Finding.external_id == item.related_finding_id,
                )
            )
            if related is None:
                raise ApiError(
                    422,
                    "related_finding_not_found",
                    f"finding {item.external_id} 关联的 {item.related_finding_id} 不存在",
                )
            root = related if related.is_cluster_root else db.get(Finding, related.cluster_id)
            if root is None:
                raise ApiError(
                    422,
                    "related_finding_not_found",
                    f"finding {item.external_id} 的聚类根不存在",
                )
        elif item.type in _REGRESSION_TYPES:
            raise ApiError(
                422,
                "missing_related_finding",
                f"finding {item.external_id} 类型为 {item.type}，必须带 related_finding_id",
            )
        title = (item.title or "").strip() or (root.title if root is not None else "")
        if not title:
            raise ApiError(
                422,
                "missing_title",
                f"finding {item.external_id} 缺少 title",
            )
        summary = item.summary or (root.summary if root is not None else "")
        expected = item.expected or (root.expected if root is not None else "")
        actual = item.actual or (root.actual if root is not None else "")
        root_cause = item.root_cause or (root.root_cause if root is not None else "")
        impact = item.impact or (root.impact if root is not None else "")
        severity = item.severity or (
            root.suggested_severity if root is not None else "major"
        )
        requirement_id = item.requirement_id or (
            root.requirement_external_id if root is not None else None
        )
        evidence = list(dict.fromkeys(item.evidence)) or (
            [item.exchange_index] if item.exchange_index is not None else []
        )
        indices = set()
        if evidence or item.type in _EVIDENCE_REQUIRED_TYPES:
            indices = set(db.scalars(select(Exchange.exchange_index).where(Exchange.run_case_id == run_case.id)))  # noqa: E501
        if any(index not in indices for index in evidence):
            raise ApiError(
                422,
                "unknown_exchange",
                f"finding {item.external_id} 引用了不存在的 exchange_index",
            )
        if finding is not None and finding.run_id != run.id:
            raise ApiError(
                409,
                "finding_run_mismatch",
                f"finding {item.external_id} 已属于其它运行，不能跨运行复用",
            )
        if finding is not None:
            if finding.is_cluster_root != (root is None) or (
                root is not None and finding.cluster_id != root.id
            ):
                raise ApiError(
                    409,
                    "finding_cluster_mismatch",
                    f"finding {item.external_id} 的聚类归属不能改写；重复复现请使用新的 external_id",
                )
        primary = item.exchange_index if item.exchange_index is not None else (evidence[0] if evidence else None)  # noqa: E501
        if finding is not None and finding.status != "pending":
            current = (
                finding.run_case_id, finding.nodeid, finding.exchange_index,
                tuple(finding.evidence or ([finding.exchange_index] if finding.exchange_index is not None else [])),  # noqa: E501
                finding.type, finding.title, finding.summary, finding.expected, finding.actual,
                finding.root_cause, finding.impact, finding.suggested_severity,
                finding.requirement_external_id,
            )
            incoming = (
                run_case.id, item.nodeid, primary, tuple(evidence), item.type,
                title, summary, expected, actual, root_cause, impact, severity, requirement_id,
            )
            if current != incoming:
                raise ApiError(
                    409,
                    "finding_already_reviewed",
                    f"finding {item.external_id} 已完成评审，不能被 AI 改写；请使用新的 external_id",
                )
            continue
        if (
            item.type in _EVIDENCE_REQUIRED_TYPES
            and not evidence
            and _evidence_missing(item.exchange_index, indices)
        ):
            raise ApiError(
                422,
                "missing_evidence",
                f"finding {item.external_id} 缺少证据：请带 exchange_index/evidence，或随 run 上传该用例的 exchanges，或上传 HAR 后等解析完成",  # noqa: E501
            )
        is_new = finding is None
        if finding is None:
            finding_id = uuid.uuid4()
            finding = Finding(
                id=finding_id,
                project_id=project_id,
                external_id=item.external_id,
                cluster_id=root.id if root is not None else finding_id,
                is_cluster_root=root is None,
                related_finding_id=related.id if related is not None else None,
                status="linked" if root is not None else "pending",
            )
            db.add(finding)
        finding.run_id = run.id
        finding.run_case_id = run_case.id
        finding.nodeid = item.nodeid
        finding.exchange_index = primary
        finding.evidence = evidence
        finding.type = item.type
        finding.title = title
        finding.summary = summary
        finding.expected, finding.actual = expected, actual
        finding.root_cause = root_cause
        finding.impact = impact
        finding.suggested_severity = severity
        finding.requirement_external_id = requirement_id
        if is_new and root is not None:
            db.flush()
            reopen_defect_on_regression(db, project_id, root.id)
    db.flush()
    linked_clusters = select(Finding.cluster_id).where(Finding.is_cluster_root.is_(False))
    stale = delete(Finding).where(
        Finding.run_id == run.id,
        Finding.status == "pending",
        Finding.is_cluster_root.is_(True),
        Finding.id.notin_(linked_clusters),
    )
    if seen:
        stale = stale.where(Finding.external_id.notin_(seen))
    db.execute(stale)
    return len(list(db.scalars(select(Finding.id).where(Finding.run_id == run.id))))
