from app.db.models.analysis import Finding
from app.schemas.ingest import FindingIn
from app.schemas.review import FindingOut
from app.services.review import can_transition


def test_defect_forward_transitions() -> None:
    assert can_transition("new", "confirmed")
    assert can_transition("confirmed", "fixing")
    assert can_transition("fixing", "fixed")
    assert can_transition("fixed", "closed")


def test_defect_can_close_before_finished() -> None:
    assert can_transition("new", "closed")
    assert can_transition("confirmed", "closed")
    assert can_transition("fixing", "closed")


def test_defect_rejects_backward_or_skipped_transitions() -> None:
    assert not can_transition("new", "fixed")
    assert not can_transition("confirmed", "new")
    assert not can_transition("closed", "new")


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
