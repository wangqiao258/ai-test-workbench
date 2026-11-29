import pytest
from pydantic import ValidationError

from app.schemas.asset import OperationIn
from app.schemas.ingest import AnalysisIn, FindingIn, RunIngestIn


def test_run_rejects_duplicate_nodeid() -> None:
    with pytest.raises(ValidationError):
        RunIngestIn(
            run={"external_id": "RUN-1", "started_at": "2026-11-29T10:00:00+08:00"},
            cases=[
                {"nodeid": "tests/test_a.py::test_a", "status": "passed"},
                {"nodeid": "tests/test_a.py::test_a", "status": "failed"},
            ],
        )


def test_analysis_rejects_duplicate_finding_id() -> None:
    with pytest.raises(ValidationError):
        AnalysisIn(
            generated_at="2026-11-29T10:00:00+08:00",
            findings=[
                {"external_id": "FND-1", "nodeid": "a::b", "type": "flaky", "title": "t"},
                {"external_id": "FND-1", "nodeid": "a::b", "type": "flaky", "title": "t"},
            ],
        )


def test_finding_title_has_database_length_limit() -> None:
    with pytest.raises(ValidationError):
        FindingIn(
            external_id="FND-1",
            nodeid="a::b",
            type="flaky",
            title="T" * 256,
        )


def test_operation_path_has_database_length_limit() -> None:
    with pytest.raises(ValidationError):
        OperationIn(external_id="op", method="GET", path="/" + "a" * 600)
