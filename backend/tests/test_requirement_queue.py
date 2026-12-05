from datetime import timedelta
from uuid import uuid4

from app.core.time import utcnow
from app.db.models.asset import WorkTicket
from app.services.requirement_queue import _release, _take, ticket_out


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
    assert result.variant_hints
    assert result.existing_cases == [{"nodeid": "a::old", "method": "permission"}]
    assert result.run_scope == ["a::test_one"]
