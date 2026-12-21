"""按「业务场景 × 验证手段」缺口派发 AI 工单；一次只给一个格子。"""

import hashlib
import json
from datetime import datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import ApiError
from app.core.time import utcnow
from app.db.models.analysis import Finding
from app.db.models.asset import CaseScenarioMarker, Requirement, WorkTicket
from app.db.models.case import TestCase
from app.db.models.run import Run, RunCase
from app.schemas.ingest import ScenarioRef
from app.schemas.query import TicketOut
from app.services.asset_views import scenario_matrix
from app.services.requirement_doc import METHOD_VARIANTS, RequirementDoc
from app.services.review import reopen_defect_on_regression

LEASE = timedelta(minutes=30)
MAX_ATTEMPTS = 3
# 单张工单一次最多新增几条用例。变体唯一索引负责"不许重复变体"，
# 这个数字负责"不许一次爆发提交"，两者互补而不是互相替代。
MAX_NEW_PER_TICKET = 3
# attempts 打满转 expired 是"转人工"，但人工可能永远不看；超期后自动重开，
# 否则该格子会被 blocked 集合永久封死（平台上没有工单板 UI 可解封）。
EXPIRED_RETRY = timedelta(days=7)
_ACTIVE = ("open", "claimed", "rework")
_BLOCKING = ("expired", "waived")


def _cells(db: Session, project_id: UUID) -> list[tuple]:
    """编译全部需求的必需格子，按风险、缺口、更新时间排序。"""
    items: list[tuple] = []
    for requirement in db.scalars(
        select(Requirement).where(Requirement.project_id == project_id)
    ):
        doc = RequirementDoc(requirement.content_md or "")
        for scene in scenario_matrix(db, project_id, requirement, doc):
            for cell in scene["methods"]:
                if cell["required"]:
                    items.append((requirement, scene, cell))
    items.sort(key=lambda item: (
        0 if item[0].kind == "risk" else 1,
        0 if item[2]["status"] == "uncovered" else 1,
        -item[0].updated_at.timestamp(),
        item[1]["key"], item[2]["method"],
    ))
    return items


def _close_stale(db: Session, project_id: UUID, cells: list[tuple]) -> None:
    statuses = {
        (scene["key"], cell["method"]): cell["status"]
        for _requirement, scene, cell in cells
    }
    tickets = db.scalars(select(WorkTicket).where(
        WorkTicket.project_id == project_id, WorkTicket.status.in_(_ACTIVE)))
    for ticket in tickets:
        status = statuses.get((ticket.scenario_key, ticket.method))
        if status == "verified":
            ticket.status, ticket.claimed_by_token_id, ticket.lease_until = "accepted", None, None
        elif status is None and ticket.status != "open":
            # open 单的格子暂时消失只是需求抖动，别把仍有价值的单直接取消；
            # 只有正在被持有的单才需要在格子消失时释放。
            ticket.status, ticket.claimed_by_token_id, ticket.lease_until = "cancelled", None, None
    db.flush()


def _should_reopen(ticket: WorkTicket, now: datetime) -> bool:
    """expired 且已超人工等待窗口 -> 该重开。waived 是最终状态，不在此列。"""
    return (
        ticket.status == "expired"
        and ticket.updated_at is not None
        and ticket.updated_at <= now - EXPIRED_RETRY
    )


def _apply_reopen(ticket: WorkTicket) -> None:
    ticket.status = "open"
    ticket.attempts = MAX_ATTEMPTS - 1
    ticket.claimed_by_token_id = None
    ticket.lease_until = None


def _reopen_stale_expired(db: Session, project_id: UUID, now: datetime) -> None:
    """expired 超期后重开，并把 attempts 归 1 次机会；waived 是人工终态，不动。"""
    tickets = db.scalars(select(WorkTicket).where(
        WorkTicket.project_id == project_id, WorkTicket.status == "expired"))
    for ticket in tickets:
        if _should_reopen(ticket, now):
            _apply_reopen(ticket)
    db.flush()


def _release(ticket: WorkTicket) -> None:
    ticket.claimed_by_token_id = None
    ticket.lease_until = None
    ticket.status = "expired" if ticket.attempts >= MAX_ATTEMPTS else "open"


def _take(ticket: WorkTicket, token_id: UUID, now: datetime) -> WorkTicket:
    ticket.status = "claimed"
    ticket.claimed_by_token_id = token_id
    ticket.attempts += 1
    ticket.lease_until = now + LEASE
    return ticket


def _new_ticket(
    project_id: UUID, token_id: UUID, requirement: Requirement, scene: dict,
    cell: dict, now: datetime,
) -> WorkTicket:
    quota = max(1, cell["minCases"] - cell["verifiedCases"])
    # 单张工单一次最多交 3 条：变体唯一索引已挡住重复变体，
    # 这里再挡住"一次爆发式提交"把格子瞬间填满的写法。
    capacity = min(MAX_NEW_PER_TICKET, cell["maxCases"] - cell["totalCases"])
    existing = [
        {"nodeid": nodeid, "method": cell["method"]}
        for nodeid in cell["caseNodeids"]
    ]
    acceptance = {
        "minNewCases": quota,
        "maxNewCases": max(1, capacity),
        "methods": [cell["method"]],
        "evidence": "each_case_has_exchange", "commitRequired": True,
        "noDuplicate": True,
        "existingCases": existing,
        "missingVariants": [item["key"] for item in cell.get("missingVariants") or []],
    }
    return WorkTicket(
        project_id=project_id,
        ticket_no=f"T-{now:%Y%m%d}-{uuid4().hex[:6].upper()}",
        kind="author_cell",
        requirement_external_id=requirement.external_id,
        section_key=scene["sectionKey"], section_hash=scene["sectionHash"],
        section_title=scene["sectionTitle"],
        scenario_key=scene["key"], method=cell["method"],
        scenario={key: scene[key] for key in ("key", "title", "given", "when", "then")},
        status="claimed", quota=quota,
        min_cases=cell["minCases"], max_cases=cell["maxCases"],
        run_scope=[], acceptance=acceptance,
        claimed_by_token_id=token_id, lease_until=now + LEASE, attempts=1,
    )


def claim_next_ticket(db: Session, project_id: UUID, token_id: UUID) -> WorkTicket | None:
    now = utcnow()
    _reopen_stale_expired(db, project_id, now)
    held = db.scalar(select(WorkTicket).where(
        WorkTicket.project_id == project_id,
        WorkTicket.claimed_by_token_id == token_id,
        WorkTicket.status.in_(("claimed", "rework")),
    ))
    if held is not None:
        if (held.lease_until is not None and held.lease_until <= now) or (
            held.attempts >= MAX_ATTEMPTS
        ):
            _release(held)
            db.flush()
        else:
            held.lease_until = now + LEASE
            db.flush()
            return held
    cells = _cells(db, project_id)
    _close_stale(db, project_id, cells)
    reusable = db.scalar(select(WorkTicket).where(
        WorkTicket.project_id == project_id,
        WorkTicket.status.in_(("open", "rework")),
        or_(WorkTicket.claimed_by_token_id.is_(None),
            WorkTicket.claimed_by_token_id == token_id),
    ).order_by(WorkTicket.created_at))
    if reusable is not None:
        if reusable.attempts >= MAX_ATTEMPTS:
            _release(reusable)
        else:
            db.flush()
            return _take(reusable, token_id, now)
        db.flush()
    active = {
        (ticket.scenario_key, ticket.method)
        for ticket in db.scalars(select(WorkTicket).where(
            WorkTicket.project_id == project_id, WorkTicket.status.in_(_ACTIVE)))
    }
    blocked = {
        (ticket.scenario_key, ticket.method)
        for ticket in db.scalars(select(WorkTicket).where(
            WorkTicket.project_id == project_id, WorkTicket.status.in_(_BLOCKING)))
    }
    for requirement, scene, cell in cells:
        key = (scene["key"], cell["method"])
        if cell["status"] == "verified" or key in active or key in blocked:
            continue
        ticket = _new_ticket(project_id, token_id, requirement, scene, cell, now)
        try:
            # 用 savepoint 隔离：并发抢同一格时部分唯一索引会拦下第二张单，
            # 只回退这次插入，不牵连本次请求里 _close_stale / 重开 expired 的写入。
            with db.begin_nested():
                db.add(ticket)
        except IntegrityError:
            return None
        return ticket
    return None


def ticket_out(ticket: WorkTicket) -> TicketOut:
    acceptance = ticket.acceptance or {}
    variants = METHOD_VARIANTS.get(ticket.method, {})
    missing = acceptance.get("missingVariants") or []
    return TicketOut(
        ticket_id=ticket.ticket_no, type=ticket.kind, status=ticket.status,
        requirement=ticket.requirement_external_id,
        section_key=ticket.section_key, section_title=ticket.section_title,
        scenario=ticket.scenario or {}, missing_method=ticket.method,
        variant_hints=[variants[key] for key in missing if key in variants],
        min_cases=ticket.min_cases, max_cases=ticket.max_cases, quota=ticket.quota,
        existing_cases=acceptance.get("existingCases") or [],
        run_scope=ticket.run_scope or [], acceptance=acceptance,
        lease_until=ticket.lease_until, attempts=ticket.attempts,
    )


def ticket_summary(db: Session, project_id: UUID, token_id: UUID) -> dict | None:
    ticket = db.scalar(select(WorkTicket).where(
        WorkTicket.project_id == project_id,
        WorkTicket.claimed_by_token_id == token_id,
        WorkTicket.status.in_(("claimed", "rework")),
    ))
    if ticket is None:
        return None
    if ticket.lease_until is not None and ticket.lease_until <= utcnow():
        _release(ticket)
        db.flush()
        return None
    return {
        "id": ticket.ticket_no, "type": ticket.kind, "status": ticket.status,
        "scenarioTitle": (ticket.scenario or {}).get("title", ""),
        "missingMethod": ticket.method, "quota": ticket.quota,
        "runScope": ticket.run_scope or [],
        "leaseUntil": ticket.lease_until.isoformat() if ticket.lease_until else None,
    }


def _ticket_for_token(
    db: Session, project_id: UUID, token_id: UUID, ticket_no: str
) -> WorkTicket:
    ticket = db.scalar(select(WorkTicket).where(
        WorkTicket.project_id == project_id, WorkTicket.ticket_no == ticket_no))
    if ticket is None:
        raise ApiError(404, "ticket_not_found", f"工单 {ticket_no} 不存在")
    if ticket.claimed_by_token_id != token_id or ticket.status not in ("claimed", "rework"):
        raise ApiError(409, "ticket_not_claimed", f"工单 {ticket_no} 不属于当前令牌或未领取")
    if ticket.lease_until is not None and ticket.lease_until <= utcnow():
        _release(ticket)
        db.flush()
        raise ApiError(409, "ticket_lease_expired", f"工单 {ticket_no} 租约已过期，请重新领取")
    return ticket


def new_case_limit(ticket: WorkTicket, existing: int | None = None) -> int:
    """本工单一次允许新增的用例上限。

    优先取派单时写入的 acceptance.maxNewCases（缺失或非法时回退
    MAX_NEW_PER_TICKET），再与格子剩余容量 max_cases - existing 取较小值。
    """
    acceptance = ticket.acceptance or {}
    if existing is None:
        existing = len(acceptance.get("existingCases") or [])
    allowed = acceptance.get("maxNewCases")
    if not isinstance(allowed, int) or isinstance(allowed, bool) or allowed < 1:
        allowed = MAX_NEW_PER_TICKET
    return max(0, min(allowed, ticket.max_cases - existing))


def bind_catalog_ticket(
    db: Session, project_id: UUID, token_id: UUID, ticket_no: str,
    cases: list[tuple[TestCase, list[ScenarioRef], list[str]]],
) -> WorkTicket:
    """catalog 登记时把新用例绑定到工单格子，并写入 runScope。"""
    ticket = _ticket_for_token(db, project_id, token_id, ticket_no)
    expected_ref = f"{ticket.requirement_external_id}#{ticket.section_key}"
    scope = list(ticket.run_scope or [])
    for test_case, scenarios, requirements in cases:
        if expected_ref not in requirements:
            raise ApiError(
                422, "ticket_section_required",
                f"用例 {test_case.nodeid} 必须关联需求章节 {expected_ref}",
            )
        methods = {
            item.method for item in scenarios if item.scenario_key == ticket.scenario_key
        }
        if methods != {ticket.method}:
            raise ApiError(
                422, "ticket_scenario_required",
                f"用例 {test_case.nodeid} 必须声明场景 {ticket.scenario_key} 的 {ticket.method} 手段",
            )
        marker = db.scalar(select(CaseScenarioMarker).where(
            CaseScenarioMarker.case_id == test_case.id,
            CaseScenarioMarker.scenario_key == ticket.scenario_key,
            CaseScenarioMarker.method == ticket.method,
        ))
        if marker is None:
            db.add(CaseScenarioMarker(
                project_id=project_id, case_id=test_case.id,
                scenario_key=ticket.scenario_key, method=ticket.method,
                source="declared",
            ))
        if test_case.nodeid not in scope:
            scope.append(test_case.nodeid)
    existing = len((ticket.acceptance or {}).get("existingCases") or [])
    if existing + len(scope) > ticket.max_cases:
        raise ApiError(409, "ticket_cell_full",
                       f"格子已超过上限 {ticket.max_cases} 条，请合并或请求人工 waiver")
    limit = new_case_limit(ticket, existing)
    if len(scope) > limit:
        raise ApiError(
            409, "ticket_new_limit",
            f"单张工单一次最多新增 {limit} 条用例，当前已绑定 {len(scope)} 条",
        )
    ticket.run_scope = scope
    db.flush()
    return ticket


def overflow_warnings(
    db: Session, project_id: UUID, requirement_ids: set[str]
) -> list[str]:
    """不带工单地声明 marker 时，格子可能被顶过 maxCases——只提示，不阻断。

    硬 cap 仍只在带 ticketId 时校验（那才有明确的格子归属）；这里给出可见性，
    避免静默把某个格子撑到远超上限。
    """
    warnings: list[str] = []
    for external_id in sorted(requirement_ids):
        requirement = db.scalar(select(Requirement).where(
            Requirement.project_id == project_id,
            Requirement.external_id == external_id,
        ))
        if requirement is None:
            continue
        doc = RequirementDoc(requirement.content_md or "")
        for scene in scenario_matrix(db, project_id, requirement, doc):
            for cell in scene["methods"]:
                if cell["maxCases"] and cell["totalCases"] > cell["maxCases"]:
                    warnings.append(
                        f"格子 {scene['key']}/{cell['method']} 已登记 {cell['totalCases']} 条，"
                        f"超过上限 {cell['maxCases']}；请合并用例或走人工 waiver。"
                    )
    return warnings


def missing_ticket_warnings(
    db: Session, project_id: UUID, token_id: UUID | None, ticket_id: str | None
) -> list[str]:
    """持有工单却未带 ticketId 时给出显式告警。

    这种情况平台过去会静默接受：用例既不绑定格子，也绕过 run_scope/quota 校验，
    施工方要到事后查库才发现白干。改成响应里当场可见。
    """
    if ticket_id is not None or token_id is None:
        return []
    held = db.scalar(select(WorkTicket).where(
        WorkTicket.project_id == project_id,
        WorkTicket.claimed_by_token_id == token_id,
        WorkTicket.status.in_(("claimed", "rework")),
    ))
    if held is None:
        return []
    return [
        f"你正持有工单 {held.ticket_no}（{held.scenario_key}/{held.method}）但本次请求未带 ticketId："
        f"用例不会绑定到该格子，覆盖矩阵不会变化，工单也不会被交卷。"
    ]


def _biz(exchange) -> dict | None:
    """HTTP 200 不代表业务成功；响应体有 code 时以业务码为准。"""
    try:
        body = json.loads(exchange.response.body or "")
    except (TypeError, ValueError):
        return None
    if not isinstance(body, dict) or not isinstance(body.get("code"), int):
        return None
    return {
        "httpStatus": exchange.status,
        "bizCode": body["code"],
        "bizMsg": str(body.get("msg") or ""),
    }


def _observed_text(result: dict) -> str:
    parts = []
    if result.get("httpStatus") is not None:
        parts.append(f"HTTP {result['httpStatus']}")
    if result.get("bizCode") is not None:
        parts.append(f"code {result['bizCode']}")
    if result.get("bizMsg"):
        parts.append(str(result["bizMsg"]))
    return " · ".join(parts) or "用例失败"


def _observed(case) -> tuple[dict, str]:
    """实际结果只保留差异：最后一条业务失败或 HTTP 非 2xx 的交换，不回显整段断言。"""
    for exchange in reversed(case.exchanges):
        biz = _biz(exchange)
        if biz is not None and biz["bizCode"] != 0:
            return {**biz, "exchangeIndex": exchange.index}, _observed_text(biz)
        if exchange.status is not None and not 200 <= exchange.status < 300:
            result = {**(biz or {}), "exchangeIndex": exchange.index, "httpStatus": exchange.status}
            return result, _observed_text(result) if biz else f"HTTP {exchange.status}"
    if case.error:
        return {}, case.error[:200]
    if case.exchanges:
        last = case.exchanges[-1]
        result = {**(_biz(last) or {}), "exchangeIndex": last.index}
        actual = _observed_text(result) if result.get("bizCode") is not None else (
            f"HTTP {last.status}" if last.status is not None else (last.error or "用例失败")
        )
        return result, actual
    return {}, "用例失败"


def _step(exchange) -> str:
    result = f"HTTP {exchange.status}" if exchange.status is not None else (exchange.error or "error")
    biz = _biz(exchange)
    if biz is not None:
        result += f" · code {biz['bizCode']}"
        if biz["bizMsg"]:
            result += f" · {biz['bizMsg']}"
    return f"{exchange.method} {exchange.url} -> {result}"


def _record_findings(
    db: Session, project_id: UUID, ticket: WorkTicket, requirement: Requirement | None,
    run_id: UUID, cases: list, scope: set[str],
) -> None:
    """失败用例直接进入平台评审队列；报告由平台按 Bug Contract 渲染。"""
    kind = requirement.kind if requirement is not None else "business"
    run = db.get(Run, run_id)
    for case in cases:
        if case.status == "passed" or case.nodeid not in scope:
            continue
        suffix = hashlib.sha1(case.nodeid.encode()).hexdigest()[:6].upper()
        external_id = f"FND-{ticket.ticket_no.removeprefix('T-')}-{suffix}"
        existing = db.scalar(select(Finding).where(
            Finding.project_id == project_id, Finding.external_id == external_id
        ))
        if existing is not None and existing.run_id == run_id:
            continue
        run_case = db.scalar(select(RunCase).where(
            RunCase.run_id == run_id, RunCase.nodeid == case.nodeid))
        root = db.scalar(select(Finding).where(
            Finding.project_id == project_id, Finding.is_cluster_root.is_(True),
            Finding.requirement_external_id == ticket.requirement_external_id,
            Finding.requirement_section_key == ticket.section_key,
            Finding.scenario_key == ticket.scenario_key,
            Finding.method == ticket.method,
        ).order_by(Finding.created_at))
        evidence = [item.index for item in case.exchanges][:20]
        observed, actual = _observed(case)
        status = observed.get("httpStatus") or next(
            (item.status for item in case.exchanges if item.status is not None), None
        )
        card = case.verification
        scenario = ticket.scenario or {}
        base_title = scenario.get("title") or ticket.section_title or ticket.method
        title = (card.title if card else "") or f"{base_title}｜{ticket.method}"
        environment = {} if run is None else {
            "branch": run.branch, "commit": run.commit_sha,
            "environment": run.environment, "startedAt": run.started_at.isoformat(),
        }
        repro = case.nodeid
        report = {
            "version": "bug-contract-v1",
            "steps": (card.steps if card else []) or [_step(item) for item in case.exchanges[:10]],
            "environment": environment,
            "repro": repro,
            "signature": hashlib.sha1(actual.encode()).hexdigest()[:12],
            "observed": observed,
        }
        expected = (card.expected if card else "") or scenario.get("then") or base_title
        actual = (card.actual if card else "") or actual
        levels = {"S1": "critical", "S2": "major", "S3": "minor", "S4": "minor"}
        severity = levels.get(card.severity if card else "") or (
            "critical" if kind == "risk" or (status is not None and status >= 500) else "major"
        )
        if existing is not None:
            existing.run_id, existing.run_case_id = run_id, run_case.id if run_case is not None else None
            existing.exchange_index, existing.evidence = (evidence[0] if evidence else None), evidence
            existing.title, existing.summary = title, actual
            existing.expected, existing.actual, existing.report = expected, actual, report
            existing.suggested_severity = severity
            db.flush()
            continue
        finding_id = uuid4()
        db.add(Finding(
            id=finding_id, project_id=project_id, external_id=external_id,
            run_id=run_id, run_case_id=run_case.id if run_case is not None else None,
            nodeid=case.nodeid, cluster_id=root.id if root is not None else finding_id,
            is_cluster_root=root is None,
            related_finding_id=root.id if root is not None else None,
            status="linked" if root is not None else "pending",
            exchange_index=evidence[0] if evidence else None, evidence=evidence,
            type="spec-mismatch", title=title,
            summary=actual,
            expected=expected, actual=actual,
            root_cause="", impact=(
                "风险场景：可能造成越权、数据泄露或安全策略失效" if kind == "risk"
                else "权限或输入校验未按业务规则生效" if ticket.method in ("permission", "negative")
                else "业务规则未按预期生效，可能影响相关功能"
            ),
            suggested_severity=severity,
            requirement_external_id=ticket.requirement_external_id,
            requirement_section_key=ticket.section_key,
            scenario_key=ticket.scenario_key, method=ticket.method,
            expected_source="scenario", report=report,
            scope="risk" if kind == "risk" else "section",
        ))
        if root is not None:
            db.flush()
            reopen_defect_on_regression(db, project_id, root.id)
    db.flush()


def accept_ticket_run(
    db: Session, project_id: UUID, token_id: UUID, ticket_no: str, run_id: UUID,
    cases: list, started_at: datetime,
) -> tuple[str, list[str]]:
    """run 上传时隐式交卷；不通过只记 rework，不删除 run。"""
    ticket = db.scalar(select(WorkTicket).where(
        WorkTicket.project_id == project_id, WorkTicket.ticket_no == ticket_no))
    if ticket is None:
        raise ApiError(404, "ticket_not_found", f"工单 {ticket_no} 不存在")
    if ticket.status == "accepted" and ticket.run_id == run_id:
        return "accepted", []
    ticket = _ticket_for_token(db, project_id, token_id, ticket_no)
    reasons: list[str] = []
    scope = set(ticket.run_scope or [])
    nodeids = {case.nodeid for case in cases}
    if not scope:
        reasons.append("catalog_required")
    elif not nodeids <= scope:
        reasons.append("run_scope_mismatch")
    elif len(nodeids) < ticket.quota:
        reasons.append("quota_not_met")
    if started_at < ticket.created_at:
        reasons.append("run_before_claim")
    requirement = db.scalar(select(Requirement).where(
        Requirement.project_id == project_id,
        Requirement.external_id == ticket.requirement_external_id,
    ))
    if requirement is None:
        reasons.append("requirement_missing")
    else:
        doc = RequirementDoc(requirement.content_md or "")
        node = doc.by_key.get(ticket.section_key)
        if node is None or doc.section_hash(node) != ticket.section_hash:
            reasons.append("requirement_changed")
    for case in cases:
        if case.status != "passed":
            reasons.append(f"case_failed:{case.nodeid}")
            if case.verification is None:
                reasons.append(f"defect_missing:{case.nodeid}")
            else:
                observed, _ = _observed(case)
                code, msg = str(observed.get("bizCode") or ""), str(observed.get("bizMsg") or "")
                actual = case.verification.actual
                if (code or msg) and code not in actual and msg not in actual:
                    reasons.append(f"defect_actual_mismatch:{case.nodeid}")
        if not case.exchanges:
            reasons.append(f"evidence_required:{case.nodeid}")
        marker = db.scalar(select(CaseScenarioMarker).join(
            TestCase, TestCase.id == CaseScenarioMarker.case_id).where(
            TestCase.project_id == project_id, TestCase.nodeid == case.nodeid,
            CaseScenarioMarker.scenario_key == ticket.scenario_key,
            CaseScenarioMarker.method == ticket.method,
        ))
        if marker is None:
            reasons.append(f"scenario_not_declared:{case.nodeid}")
    soft = ("case_failed:", "defect_missing:", "defect_actual_mismatch:")
    if any(case.status != "passed" for case in cases) and not any(
        not reason.startswith(soft) for reason in reasons
    ):
        _record_findings(db, project_id, ticket, requirement, run_id, cases, scope)
    if reasons:
        ticket.status = "rework"
        ticket.lease_until = utcnow() + LEASE
        if ticket.attempts >= MAX_ATTEMPTS:
            _release(ticket)
        db.flush()
        return ticket.status, sorted(set(reasons))
    ticket.status, ticket.run_id = "accepted", run_id
    ticket.claimed_by_token_id = None
    ticket.lease_until = None
    db.flush()
    return "accepted", []
