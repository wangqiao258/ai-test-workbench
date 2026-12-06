from datetime import timedelta
from uuid import uuid4

from app.core.time import utcnow
from app.db.models.asset import WorkTicket
from app.services.requirement_queue import (
    EXPIRED_RETRY,
    MAX_ATTEMPTS,
    _apply_reopen,
    _release,
    _should_reopen,
    _take,
    ticket_out,
)


def _ticket(**fields) -> WorkTicket:
    values = {
        "project_id": uuid4(), "ticket_no": "T-20261206-ABC123",
        "kind": "author_cell", "requirement_external_id": "REQ",
        "section_key": "k1", "section_hash": "h1", "section_title": "查询条件",
        "scenario_key": "s1", "method": "permission",
        "scenario": {"key": "s1", "title": "跨租户不可见"},
        "status": "claimed", "quota": 2, "min_cases": 2, "max_cases": 3,
        "run_scope": ["a::test_one"], "attempts": 1,
        "acceptance": {"existingCases": [{"nodeid": "a::old", "method": "permission"}]},
    }
    values.update(fields)
    return WorkTicket(**values)


def test_release_reopens_until_attempt_limit() -> None:
    ticket = _ticket(attempts=2, claimed_by_token_id=uuid4(), lease_until=utcnow())
    _release(ticket)
    assert ticket.status == "open"
    assert ticket.claimed_by_token_id is None and ticket.lease_until is None


def test_release_expires_after_attempt_limit() -> None:
    ticket = _ticket(attempts=3, claimed_by_token_id=uuid4())
    _release(ticket)
    assert ticket.status == "expired"
    assert ticket.claimed_by_token_id is None


def test_take_claims_with_lease_and_counts_attempt() -> None:
    token_id, now = uuid4(), utcnow()
    ticket = _take(_ticket(status="open", attempts=1, claimed_by_token_id=None), token_id, now)
    assert ticket.status == "claimed"
    assert ticket.claimed_by_token_id == token_id
    assert ticket.attempts == 2
    assert ticket.lease_until == now + timedelta(minutes=30)


def test_ticket_out_exposes_one_cell_and_run_scope() -> None:
    result = ticket_out(_ticket())
    assert result.ticket_id == "T-20261206-ABC123"
    assert result.missing_method == "permission"
    assert result.quota == 2 and result.max_cases == 3
    assert result.existing_cases == [{"nodeid": "a::old", "method": "permission"}]
    assert result.run_scope == ["a::test_one"]


def test_ticket_out_hints_only_missing_variants() -> None:
    """variantHints 只列尚未覆盖的变体，不再无条件回整张词表。"""
    ticket = _ticket(acceptance={
        "existingCases": [],
        "missingVariants": ["low_role", "cross_tenant"],
    })
    result = ticket_out(ticket)
    assert result.variant_hints == ["低权限账号", "跨租户 token"]

    # 没有缺失变体时不应给出误导性提示
    empty = ticket_out(_ticket(acceptance={"existingCases": []}))
    assert empty.variant_hints == []


def test_single_ticket_caps_new_cases_at_three() -> None:
    """单张工单一次最多新增 3 条，防止爆发式提交把格子瞬间填满。"""
    from app.services.requirement_queue import MAX_NEW_PER_TICKET, _new_ticket

    cell = {
        "method": "contract", "minCases": 1, "verifiedCases": 0,
        "maxCases": 3, "totalCases": 0, "caseNodeids": [],
        "missingVariants": [{"key": "success", "label": "成功路径"}],
    }
    ticket = _new_ticket(
        uuid4(), uuid4(), type("R", (), {"external_id": "REQ"})(),
        {"key": "s1", "sectionKey": "k1", "sectionHash": "h1",
         "sectionTitle": "t", "title": "t", "given": "g", "when": "w", "then": "n"},
        cell, utcnow(),
    )
    assert ticket.acceptance["maxNewCases"] == MAX_NEW_PER_TICKET
    assert ticket.acceptance["missingVariants"] == ["success"]


def test_expired_reopens_only_after_retry_window() -> None:
    """expired 超期才回 open；未到期仍转人工。否则格子被永久封死。"""
    now = utcnow()
    stale = _ticket(status="expired", attempts=MAX_ATTEMPTS)
    stale.updated_at = now - EXPIRED_RETRY - timedelta(hours=1)
    fresh = _ticket(status="expired", attempts=MAX_ATTEMPTS)
    fresh.updated_at = now

    assert _should_reopen(stale, now) is True
    assert _should_reopen(fresh, now) is False


def test_apply_reopen_keeps_one_attempt_left() -> None:
    """重开后 attempts 必须是 MAX-1，再失败一次才会又过期。"""
    ticket = _ticket(status="expired", attempts=MAX_ATTEMPTS,
                     claimed_by_token_id=uuid4(), lease_until=utcnow())
    _apply_reopen(ticket)
    assert ticket.status == "open"
    assert ticket.attempts == MAX_ATTEMPTS - 1
    assert ticket.claimed_by_token_id is None
    assert ticket.lease_until is None


def test_waived_is_never_reopened() -> None:
    """waived 是人工接受，不能被自动重开重新派单。"""
    now = utcnow()
    ticket = _ticket(status="waived")
    ticket.updated_at = now - EXPIRED_RETRY * 10
    assert _should_reopen(ticket, now) is False
