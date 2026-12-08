import hashlib
import json
import re
import unicodedata
import uuid
from datetime import datetime

from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from app.core.errors import ApiError
from app.core.frameworks import AD_HOC_FRAMEWORK
from app.core.time import utcnow
from app.db.models.analysis import Finding
from app.db.models.asset import CaseScenarioMarker
from app.db.models.case import TestCase
from app.db.models.project import Project
from app.db.models.run import Artifact, Exchange, Run, RunCase
from app.schemas.ingest import (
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
from app.services.requirement_doc import METHOD_VARIANTS
from app.services.requirement_queue import (
    accept_ticket_run,
    bind_catalog_ticket,
    missing_ticket_warnings,
    overflow_warnings,
)
from app.services.storage import LocalStorage

BODY_INLINE_LIMIT = 64 * 1024


def _case_scope(case: CaseBase) -> str:
    has_section = any("#" in item for item in case.requirements)
    scope = case.scope or ("section" if has_section else "document" if case.requirements else "exploratory")
    if scope == "section" and not has_section:
        raise ApiError(422, "section_scope_required", "scope=section 必须提供 需求ID#nodeKey")
    return scope

def _normalize_repo(value: str) -> str:
    """去掉协议、账号与 .git 后缀，并把 scp 写法的 host:path 归一为 host/path。"""
    text = re.sub(r"^[a-z0-9+.-]+://", "", (value or "").strip().lower()).split("@")[-1]
    return re.sub(r":(?!\d)", "/", text, count=1).removesuffix(".git").rstrip("/")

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
    db: Session, project_id: uuid.UUID, payload: RunIngestIn, storage: LocalStorage,
    token_id: uuid.UUID | None = None,
) -> RunIngestOut:
    project = db.get(Project, project_id)
    strict_cases = project is not None and project.case_policy == "strict"
    cases: list[CaseIn] = []
    rejected: list[dict] = []
    for index, case in enumerate(payload.cases):
        scope = _case_scope(case)
        if scope in ("risk", "operation") and not case.exchanges:
            rejected.append({"index": index, "nodeid": case.nodeid, "code": "evidence_required",
                             "message": "risk/operation 用例必须随 run 上传 exchanges"})
            continue
        fingerprint = _case_fingerprint(case.tags, case.name, case.nodeid)
        error = _strict_case_error(db, project_id, case, fingerprint) if strict_cases else None
        if error is None:
            cases.append(case)
        else:
            rejected.append({"index": index, "nodeid": case.nodeid, "code": error.code,
                             "message": error.message, "details": error.details})
    if payload.validate_only:
        return RunIngestOut(
            run_id=uuid.UUID(int=0), external_id=payload.run.external_id,
            case_count=len(cases), exchange_count=0, finding_count=0, rejected=rejected,
            warnings=missing_ticket_warnings(db, project_id, token_id, payload.ticket_id),
        )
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
        run_case.verification = case.verification.model_dump() if case.verification else None
        db.flush()

        if test_case is not None:
            replace_requirement_markers(
                db, project_id, test_case.id, case.requirements, _case_scope(case))
            bind_declared_scenarios(db, project_id, test_case.id, case.scenarios)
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
    run.updated_at = utcnow()
    db.flush()
    finding_count = 0
    ticket_status, rework_reasons = None, []
    if payload.ticket_id:
        if token_id is None:
            raise ApiError(403, "ticket_requires_token", "工单只能由领取它的项目令牌交卷")
        ticket_status, rework_reasons = accept_ticket_run(
            db, project_id, token_id, payload.ticket_id, run.id, cases, payload.run.started_at
        )
        finding_count = db.scalar(select(func.count(Finding.id)).where(
            Finding.run_id == run.id)) or 0

    return RunIngestOut(
        run_id=run.id, external_id=run.external_id, case_count=len(cases),
        exchange_count=exchange_count, finding_count=finding_count,
        duplicate_case_count=duplicate_case_count, rejected=rejected,
        ticket_id=payload.ticket_id, ticket_status=ticket_status,
        rework_reasons=rework_reasons,
        warnings=missing_ticket_warnings(db, project_id, token_id, payload.ticket_id),
    )

def _upsert_case(
    db: Session, project_id: uuid.UUID, case: CaseBase, now: datetime
) -> TestCase:
    fingerprint = _case_fingerprint(case.tags, case.name, case.nodeid)
    scope = _case_scope(case)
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
            name=case.name or case.nodeid.split("::")[-1], tags=case.tags, scope=scope,
            first_seen_at=now, last_seen_at=now,
        )
        db.add(test_case)
        db.flush()
    else:
        if test_case.nodeid == case.nodeid:
            test_case.file = case.file or test_case.file
            test_case.name = case.name or test_case.name
            test_case.tags = case.tags
        test_case.scope = scope
        test_case.fingerprint = fingerprint
        test_case.last_seen_at = now
    return test_case

def upsert_catalog(
    db: Session, project_id: uuid.UUID, payload: CatalogIn,
    token_id: uuid.UUID | None = None,
) -> CatalogOut:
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
        return CatalogOut(
            case_count=len(payload.cases), marker_count=0, claims=claims,
            warnings=missing_ticket_warnings(db, project_id, token_id, payload.ticket_id),
        )

    now = utcnow()
    marker_count = 0
    affected_case_ids: list[uuid.UUID] = []
    duplicates: list[DuplicateCaseOut] = []
    bound_cases: list[tuple[TestCase, list, list[str]]] = []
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
            db, project_id, test_case.id, case.requirements, _case_scope(case)
        )
        if payload.ticket_id:
            bound_cases.append((test_case, case.scenarios, case.requirements))
        db.flush()
    rebuild_case_operation_markers(db, project_id, affected_case_ids)
    ticket = None
    if payload.ticket_id:
        if token_id is None:
            raise ApiError(403, "ticket_requires_token", "工单只能由领取它的项目令牌登记")
        if duplicates:
            raise ApiError(
                409, "ticket_duplicate_case",
                f"工单新增用例不能与已有用例指纹重复：{duplicates[0].existing_nodeid}",
                details={"existingNodeid": duplicates[0].existing_nodeid},
            )
        ticket = bind_catalog_ticket(db, project_id, token_id, payload.ticket_id, bound_cases)
    return CatalogOut(
        case_count=len(payload.cases),
        marker_count=marker_count,
        duplicate_count=len(duplicates),
        duplicates=duplicates,
        ticket_id=payload.ticket_id,
        ticket_status=ticket.status if ticket is not None else None,
        run_scope=list(ticket.run_scope) if ticket is not None else [],
        warnings=missing_ticket_warnings(db, project_id, token_id, payload.ticket_id)
        + overflow_warnings(db, project_id, {
            ref.rpartition("#")[0] for case in payload.cases for ref in case.requirements
        }),
    )

def bind_declared_scenarios(
    db: Session, project_id: uuid.UUID, case_id: uuid.UUID, scenarios: list
) -> int:
    """把 run 里声明的 scenarios 落成 marker，并校验变体。

    CaseIn.scenarios 一直被解析和校验，却从未写入 case_scenario_marker——
    声明被静默丢弃，导致 explicit 分支永远走不到、只能靠名字猜手段。

    变体校验是防刷的关键：同一格子的同一变体只能占一条用例，否则
    `test_x_1` / `test_x_2` 这类同族变种会把格子刷满而覆盖并未真的变深。
    """
    added = 0
    for item in scenarios:
        variant = (item.variant or "").strip()
        allowed = METHOD_VARIANTS.get(item.method, {})
        if variant:
            if variant not in allowed:
                raise ApiError(
                    422, "unknown_scenario_variant",
                    f"未知变体 {variant!r}（{item.method}）；可选：{', '.join(allowed)}",
                )
            taken = db.scalar(select(CaseScenarioMarker.case_id).where(
                CaseScenarioMarker.project_id == project_id,
                CaseScenarioMarker.scenario_key == item.scenario_key,
                CaseScenarioMarker.method == item.method,
                CaseScenarioMarker.variant_key == variant,
            ))
            if taken is not None and taken != case_id:
                raise ApiError(
                    409, "scenario_variant_taken",
                    f"格子 {item.scenario_key}/{item.method} 的变体 {variant} 已由用例 "
                    f"{taken} 占用；请改声明未覆盖的变体，不要用 +1/+2/+3 式重复用例凑数",
                )
        exists = db.scalar(select(CaseScenarioMarker.id).where(
            CaseScenarioMarker.case_id == case_id,
            CaseScenarioMarker.scenario_key == item.scenario_key,
            CaseScenarioMarker.method == item.method,
        ))
        if exists is not None:
            continue
        db.add(CaseScenarioMarker(
            project_id=project_id, case_id=case_id,
            scenario_key=item.scenario_key, method=item.method,
            variant_key=variant, source="declared",
        ))
        added += 1
    return added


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



