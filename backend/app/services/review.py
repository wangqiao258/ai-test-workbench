import secrets
import uuid
from datetime import datetime, timedelta
from urllib.parse import quote

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.agent_rules import PROMPT_VERSION, render_prompt
from app.core.config import get_settings
from app.core.errors import ApiError
from app.core.secrets import encrypt_secret
from app.core.security import hash_api_token
from app.core.time import utcnow
from app.db.models.analysis import Finding
from app.db.models.asset import CaseOperationMarker, Operation
from app.db.models.project import Project
from app.db.models.review import AiTicket, Defect, DefectEvent, Judgment
from app.db.models.run import Exchange, Run, RunCase
from app.schemas.agent import AiTicketOut
from app.schemas.review import (
    DefectDecisionOut,
    DefectOut,
    FindingOccurrenceOut,
    FindingOut,
    JudgeOut,
)
from app.services.lookups import load_by_external_id, load_by_number
from app.services.operations import compile_path

DEFECT_TRANSITIONS: dict[str, set[str]] = {
    "open": {"closed"},
    "closed": set(),
}

VERDICT_STATUS = {
    "confirm": "confirmed",
    "reject": "rejected",
    "false-positive": "false-positive",
}


def actor_name(display_name: str | None, username: str | None) -> str:
    return display_name or username or "系统"


def load_finding(db: Session, project_id: uuid.UUID, finding_id: str) -> Finding:
    return load_by_external_id(
        db,
        Finding,
        project_id,
        finding_id,
        error_code="finding_not_found",
        message="AI finding 不存在",
    )


def load_defect(db: Session, project_id: uuid.UUID, defect_id: str) -> Defect:
    return load_by_number(
        db,
        Defect,
        project_id,
        defect_id,
        error_code="defect_not_found",
        message="缺陷不存在",
    )


def issue_ai_ticket(
    db: Session, project_id: uuid.UUID, *, kind: str, resource_id: str,
    run_ref: str | None, nodeid: str | None, ttl_minutes: int,
) -> tuple[str, datetime]:
    """签发服务端存储的短票据：URL 只带 22 个字符，避免 AI 转抄长 token 时改字。"""
    now = utcnow()
    # 过期票据保留 7 天供排查，签发时顺手清理更早的历史行，避免表无界增长。
    db.execute(delete(AiTicket).where(AiTicket.expires_at < now - timedelta(days=7)))
    token = secrets.token_urlsafe(16)
    expires_at = now + timedelta(minutes=ttl_minutes)
    db.add(AiTicket(project_id=project_id, resource=f"{kind.removesuffix('s')}:{resource_id}",
                    run_ref=run_ref, nodeid=nodeid, token_hash=hash_api_token(token),
                    token_ciphertext=encrypt_secret(token), expires_at=expires_at))
    db.commit()
    return token, expires_at


def _ai_ticket(
    db: Session,
    project_id: uuid.UUID,
    *,
    kind: str,
    resource_id: str,
    run_ref: str | None,
    nodeid: str | None,
    origin: str,
) -> AiTicketOut:
    ttl = get_settings().ai_ticket_ttl_minutes
    token, expires_at = issue_ai_ticket(
        db,
        project_id,
        kind=kind,
        resource_id=resource_id,
        run_ref=run_ref,
        nodeid=nodeid,
        ttl_minutes=ttl,
    )
    url = f"/ingest/v1/{kind}/{quote(resource_id, safe='')}?ticket={quote(token, safe='')}"
    return AiTicketOut(
        url=url,
        expires_at=expires_at,
        ttl_seconds=ttl * 60,
        prompt=render_prompt(
            f"{kind.removesuffix('s')}_ticket",
            ref=resource_id,
            origin=origin,
            url=url,
            minutes=ttl,
            expires=expires_at.isoformat(),
        ),
        prompt_version=PROMPT_VERSION,
    )


def finding_ai_ticket(db: Session, finding: Finding, *, origin: str) -> AiTicketOut:
    latest = db.scalar(
        select(Finding)
        .where(Finding.project_id == finding.project_id, Finding.cluster_id == finding.cluster_id)
        .order_by(Finding.created_at.desc(), Finding.external_id.desc())
    )
    target = latest or finding
    run = db.get(Run, target.run_id)
    return _ai_ticket(
        db,
        finding.project_id,
        kind="findings",
        resource_id=finding.external_id,
        run_ref=run.external_id if run is not None else None,
        nodeid=target.nodeid,
        origin=origin,
    )


def defect_ai_ticket(db: Session, defect: Defect, *, origin: str) -> AiTicketOut:
    run = db.get(Run, defect.run_id) if defect.run_id is not None else None
    return _ai_ticket(
        db,
        defect.project_id,
        kind="defects",
        resource_id=defect.number,
        run_ref=run.external_id if run is not None else None,
        nodeid=defect.nodeid or None,
        origin=origin,
    )


def can_transition(from_status: str, to_status: str) -> bool:
    return to_status in DEFECT_TRANSITIONS.get(from_status, set())


def match_operation_id(
    operations: list[Operation], method: str, path_norm: str
) -> str | None:
    """按请求方法 + 归一化路径匹配接口契约；静态路径优先，歧义则不匹配。"""
    matches = [
        operation
        for operation in operations
        if operation.method.upper() == method.upper()
        and compile_path(operation.path).fullmatch(path_norm)
    ]
    if not matches:
        return None
    best = min(operation.path.count("{") for operation in matches)
    winners = [operation for operation in matches if operation.path.count("{") == best]
    return winners[0].external_id if len(winners) == 1 else None


def resolve_finding_operation_id(
    db: Session, finding: Finding, operations: list[Operation] | None = None
) -> str | None:
    if operations is None:
        operations = list(
            db.scalars(select(Operation).where(Operation.project_id == finding.project_id))
        )
    run_case_id = finding.run_case_id
    if run_case_id is None:
        run_case = db.scalar(
            select(RunCase).where(
                RunCase.run_id == finding.run_id, RunCase.nodeid == finding.nodeid
            )
        )
    else:
        run_case = db.get(RunCase, run_case_id)

    if run_case is not None and finding.exchange_index is not None:
        exchange = db.scalar(
            select(Exchange).where(
                Exchange.run_case_id == run_case.id,
                Exchange.exchange_index == finding.exchange_index,
            )
        )
        if exchange is not None:
            matched = match_operation_id(
                operations, exchange.method, exchange.path_norm
            )
            if matched is not None:
                return matched

    if run_case is not None and run_case.case_id is not None:
        markers = list(
            db.scalars(
                select(CaseOperationMarker).where(
                    CaseOperationMarker.case_id == run_case.case_id
                )
            )
        )
        if len(markers) == 1:
            return markers[0].operation_external_id
    return None


def _load_cluster_occurrences(
    db: Session,
    project_id: uuid.UUID,
    roots: list[Finding],
) -> dict[uuid.UUID, list[FindingOccurrenceOut]]:
    if not roots:
        return {}
    root_ids = [root.id for root in roots]
    members = list(
        db.scalars(
            select(Finding)
            .where(Finding.project_id == project_id, Finding.cluster_id.in_(root_ids))
            .order_by(Finding.created_at, Finding.external_id)
        )
    )
    run_ids = {member.run_id for member in members}
    run_map = (
        dict(db.execute(select(Run.id, Run.external_id).where(Run.id.in_(run_ids))).all())
        if run_ids
        else {}
    )
    related_ids = {member.related_finding_id for member in members if member.related_finding_id}
    related_map = (
        dict(
            db.execute(
                select(Finding.id, Finding.external_id).where(Finding.id.in_(related_ids))
            ).all()
        )
        if related_ids
        else {}
    )
    defect_map = dict(
        db.execute(
            select(Defect.finding_id, Defect.number).where(
                Defect.project_id == project_id, Defect.finding_id.in_(root_ids)
            )
        ).all()
    )
    grouped: dict[uuid.UUID, list[Finding]] = {}
    for member in members:
        grouped.setdefault(member.cluster_id, []).append(member)
    result: dict[uuid.UUID, list[FindingOccurrenceOut]] = {}
    for root in roots:
        items = grouped.get(root.id) or []
        if not any(item.id == root.id for item in items):
            items = [root, *items]
        defect_number = defect_map.get(root.id)
        result[root.id] = [
            FindingOccurrenceOut(
                id=item.external_id,
                run_id=item.run_id,
                run_external_id=run_map.get(item.run_id, ""),
                nodeid=item.nodeid,
                type=item.type,
                title=item.title,
                summary=item.summary,
                expected=item.expected,
                actual=item.actual,
                root_cause=item.root_cause,
                impact=item.impact,
                suggested_severity=item.suggested_severity,
                exchange_index=item.exchange_index,
                evidence=list(
                    item.evidence
                    or ([item.exchange_index] if item.exchange_index is not None else [])
                ),
                requirement_id=item.requirement_external_id,
                status=item.status,
                defect_id=defect_number,
                related_finding_id=related_map.get(item.related_finding_id),
                created_at=item.created_at,
            )
            for item in items
        ]
    return result


def build_finding_out(
    finding: Finding,
    *,
    run_external_id: str,
    operation_id: str | None,
    defect_number: str | None,
    occurrences: list[FindingOccurrenceOut] | None = None,
) -> FindingOut:
    items = occurrences or []
    return FindingOut(
        id=finding.external_id,
        run_id=finding.run_id,
        run_external_id=run_external_id,
        nodeid=finding.nodeid,
        type=finding.type,
        title=finding.title,
        summary=finding.summary,
        expected=finding.expected,
        actual=finding.actual,
        root_cause=finding.root_cause,
        impact=finding.impact,
        suggested_severity=finding.suggested_severity,
        exchange_index=finding.exchange_index,
        evidence=list(
            finding.evidence
            or ([finding.exchange_index] if finding.exchange_index is not None else [])
        ),
        requirement_id=finding.requirement_external_id,
        operation_id=operation_id,
        status=finding.status,
        note=finding.note,
        judged_at=finding.judged_at,
        defect_id=defect_number,
        cluster_id=finding.external_id,
        is_cluster_root=finding.is_cluster_root,
        occurrence_count=len(items) or 1,
        first_seen_at=items[0].created_at if items else finding.created_at,
        last_seen_at=items[-1].created_at if items else finding.created_at,
        occurrences=items,
        created_at=finding.created_at,
    )


def build_defect_out(
    defect: Defect,
    *,
    finding_external_id: str | None,
    run_external_id: str | None,
) -> DefectOut:
    return DefectOut(
        id=defect.number,
        title=defect.title,
        severity=defect.severity,
        status=defect.status,
        finding_id=finding_external_id,
        run_id=defect.run_id,
        run_external_id=run_external_id,
        nodeid=defect.nodeid,
        requirement_id=defect.requirement_external_id,
        operation_id=defect.operation_external_id,
        exchange_index=defect.exchange_index,
        evidence_summary=defect.evidence_summary,
        source=defect.source,
        decision=DefectDecisionOut(
            verdict=defect.decision_verdict,
            note=defect.decision_note,
            at=defect.decided_at,
        ),
        version=defect.version,
        created_at=defect.created_at,
        updated_at=defect.updated_at,
    )


def _evidence_summary(run: Run | None, finding: Finding) -> str:
    run_id = run.external_id if run is not None else str(finding.run_id)
    evidence = list(finding.evidence or [])
    if evidence:
        steps = "、".join(f"第 {index + 1} 次" for index in evidence)
        return f"{run_id} / {finding.nodeid} / {steps}"
    if finding.exchange_index is not None:
        return f"{run_id} / {finding.nodeid} / 第 {finding.exchange_index + 1} 次交换"
    return f"{run_id} / {finding.nodeid}"


def _change_defect_status(
    db: Session,
    defect: Defect,
    to_status: str,
    actor_user_id: uuid.UUID | None,
    note: str,
) -> None:
    from_status = defect.status
    old_version = defect.version
    defect.status = to_status
    defect.version = old_version + 1
    db.add(
        DefectEvent(
            project_id=defect.project_id,
            defect_id=defect.id,
            from_status=from_status,
            to_status=to_status,
            note=note,
            actor_user_id=actor_user_id,
        )
    )


def reopen_defect_on_regression(
    db: Session, project_id: uuid.UUID, root_finding_id: uuid.UUID
) -> Defect | None:
    defect = db.execute(
        select(Defect)
        .where(Defect.project_id == project_id, Defect.finding_id == root_finding_id)
        .with_for_update()
    ).scalar_one_or_none()
    if defect is None or defect.status != "closed":
        return None
    _change_defect_status(
        db, defect, "open", None, note="回归复现，自动重新打开"
    )
    return defect


def judge_finding(
    db: Session,
    project_id: uuid.UUID,
    finding_external_id: str,
    verdict: str,
    note: str,
    actor_user_id: uuid.UUID,
) -> JudgeOut:
    finding = db.execute(
        select(Finding)
        .where(Finding.project_id == project_id, Finding.external_id == finding_external_id)
        .with_for_update()
    ).scalar_one_or_none()
    if finding is None:
        raise ApiError(404, "finding_not_found", "AI finding 不存在")
    if not finding.is_cluster_root:
        root = db.get(Finding, finding.cluster_id)
        if root is not None:
            finding = root

    now = utcnow()
    run = db.get(Run, finding.run_id)
    operations = list(
        db.scalars(select(Operation).where(Operation.project_id == project_id))
    )
    operation_id = resolve_finding_operation_id(db, finding, operations)
    defect = db.scalar(select(Defect).where(Defect.finding_id == finding.id))

    if verdict == "confirm":
        if defect is None:
            project = db.execute(
                select(Project).where(Project.id == project_id).with_for_update()
            ).scalar_one()
            project.defect_seq += 1
            defect = Defect(
                project_id=project_id,
                number=f"DEF-{project.defect_seq:04d}",
                finding_id=finding.id,
                run_id=finding.run_id,
                nodeid=finding.nodeid,
                exchange_index=finding.exchange_index,
                requirement_external_id=finding.requirement_external_id,
                operation_external_id=operation_id,
                title=finding.title,
                severity=finding.suggested_severity,
                status="open",
                evidence_summary=_evidence_summary(run, finding),
                source="AI 评审",
                decision_verdict=verdict,
                decision_note=note,
                decided_at=now,
                version=1,
            )
            db.add(defect)
            db.flush()
            db.add(
                DefectEvent(
                    project_id=project_id,
                    defect_id=defect.id,
                    from_status=None,
                    to_status="open",
                    note="finding 确认后生成",
                    actor_user_id=actor_user_id,
                )
            )
        elif defect.status == "closed":
            _change_defect_status(
                db, defect, "open", actor_user_id, note="重新确认 finding，缺陷重新打开"
            )
    elif defect is not None and defect.status != "closed":
        _change_defect_status(
            db, defect, "closed", actor_user_id, note="finding 复议驳回，关闭缺陷"
        )

    finding.status = VERDICT_STATUS[verdict]
    finding.note = note
    finding.judged_at = now
    db.add(
        Judgment(
            project_id=project_id,
            finding_id=finding.id,
            defect_id=defect.id if defect is not None else None,
            verdict=verdict,
            note=note,
            actor_user_id=actor_user_id,
        )
    )
    db.flush()

    return JudgeOut(
        finding=build_finding_out(
            finding,
            run_external_id=run.external_id if run is not None else "",
            operation_id=operation_id,
            defect_number=defect.number if defect is not None else None,
            occurrences=_load_cluster_occurrences(db, project_id, [finding]).get(finding.id),
        ),
        defect=build_defect_out(
            defect,
            finding_external_id=finding.external_id,
            run_external_id=run.external_id if run is not None else None,
        )
        if defect is not None
        else None,
    )


def update_defect_status(
    db: Session,
    project_id: uuid.UUID,
    defect_number: str,
    to_status: str,
    version: int | None,
    actor_user_id: uuid.UUID,
) -> Defect:
    defect = db.execute(
        select(Defect)
        .where(Defect.project_id == project_id, Defect.number == defect_number)
        .with_for_update()
    ).scalar_one_or_none()
    if defect is None:
        raise ApiError(404, "defect_not_found", "缺陷不存在")
    if version is not None and defect.version != version:
        raise ApiError(
            409,
            "version_conflict",
            "缺陷已被其他人更新，请刷新后重试",
            details={"expected": defect.version, "received": version},
        )
    if defect.status == to_status:
        return defect
    if not can_transition(defect.status, to_status):
        raise ApiError(
            409,
            "invalid_defect_transition",
            f"缺陷状态不能从 {defect.status} 流转到 {to_status}",
            details={"from": defect.status, "to": to_status},
        )
    _change_defect_status(db, defect, to_status, actor_user_id, note="人工更新缺陷状态")
    db.flush()
    return defect
