import pytest
from pydantic import ValidationError

from app.schemas.asset import OperationIn
from app.schemas.ingest import RunIngestIn


def test_run_rejects_duplicate_nodeid() -> None:
    with pytest.raises(ValidationError):
        RunIngestIn(
            run={"external_id": "RUN-1", "started_at": "2026-11-29T10:00:00+08:00"},
            cases=[
                {"nodeid": "tests/test_a.py::test_a", "status": "passed"},
                {"nodeid": "tests/test_a.py::test_a", "status": "failed"},
            ],
        )


def test_run_ingest_ignores_legacy_analysis() -> None:
    """AI 不能再通过 run 载荷写 finding；旧 analysis 字段被忽略。"""
    payload = RunIngestIn(
        run={"external_id": "RUN-1", "started_at": "2026-11-29T10:00:00+08:00"},
        analysis={"findings": [{"external_id": "FND-1", "nodeid": "a::b"}]},
    )
    assert not hasattr(payload, "analysis")


def test_case_scenario_method_is_validated() -> None:
    with pytest.raises(ValidationError):
        RunIngestIn(
            run={"external_id": "RUN-1", "started_at": "2026-11-29T10:00:00+08:00"},
            cases=[
                {
                    "nodeid": "a::b",
                    "status": "passed",
                    "scenarios": [{"scenario_key": "s1", "method": "unknown"}],
                }
            ],
        )


def test_operation_path_has_database_length_limit() -> None:
    with pytest.raises(ValidationError):
        OperationIn(external_id="op", method="GET", path="/" + "a" * 600)


def test_operation_long_summary_is_truncated_not_rejected() -> None:
    """被测系统 OpenAPI 里存在 400+ 字符的 summary，不能因此让整份契约导入失败。"""
    operation = OperationIn(
        external_id="op",
        method="GET",
        path="/x",
        summary="跟进员工画像 - 添加标签弹框数据：" + "长" * 400,
        tag="人" * 100,
    )
    assert len(operation.summary) == 255
    assert len(operation.tag) == 64
