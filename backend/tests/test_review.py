from app.db.models.analysis import Finding
from app.schemas.ingest import FindingIn
from app.schemas.review import FindingOut
from app.services.review import can_transition


def test_open_defect_can_close() -> None:
    assert can_transition("open", "closed")


def test_closed_defect_is_terminal() -> None:
    assert not can_transition("closed", "open")
    assert not can_transition("closed", "closed")


def test_defect_rejects_legacy_and_unknown_statuses() -> None:
    assert not can_transition("open", "fixing")
    assert not can_transition("new", "closed")
    assert not can_transition("confirmed", "open")


def test_finding_contract_drops_confidence() -> None:
    assert "confidence" not in FindingOut.model_fields
    assert "confidence" not in Finding.__table__.columns
    item = FindingIn(
        external_id="FND-1",
        nodeid="tests/test_a.py::test_a",
        type="contract",
        title="t",
        confidence=0.9,
    )
    assert not hasattr(item, "confidence")
