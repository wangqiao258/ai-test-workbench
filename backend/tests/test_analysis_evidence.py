from app.services.ingestion import _EVIDENCE_REQUIRED_TYPES, _evidence_missing


def test_evidence_required_types() -> None:
    assert _EVIDENCE_REQUIRED_TYPES == {"contract", "regression", "spec-mismatch"}


def test_missing_when_no_index_and_no_exchanges() -> None:
    assert _evidence_missing(None, set())


def test_evidence_accepted_by_index_or_existing_exchanges() -> None:
    assert not _evidence_missing(1, {0, 1})
    assert not _evidence_missing(None, {0})
    assert _evidence_missing(2, {0, 1})
