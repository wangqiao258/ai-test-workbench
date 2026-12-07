import pytest
from pydantic import ValidationError

from app.schemas.ingest import RunIngestIn
from app.services.requirement_queue import _observed


def test_defect_card_is_strict() -> None:
    """缺陷报告卡由后端 schema 强制；旧 hypothesis/confidence 直接拒绝。"""
    payload = RunIngestIn(
        run={"external_id": "RUN-1", "started_at": "2026-12-07T10:00:00+08:00"},
        cases=[
            {
                "nodeid": "tests/test_a.py::test_a",
                "status": "failed",
                "verification": {
                    "title": "登录失败：返回业务码 500",
                    "steps": ["打开登录页", "提交账号密码"],
                    "actual": "HTTP 500 · 系统异常",
                    "expected": "HTTP 200 · code 0",
                    "severity": "S2",
                },
            }
        ],
    )
    assert payload.cases[0].verification.severity == "S2"
    with pytest.raises(ValidationError):
        RunIngestIn(
            run={"external_id": "RUN-2", "started_at": "2026-12-07T10:00:00+08:00"},
            cases=[
                {
                    "nodeid": "tests/test_a.py::test_a",
                    "status": "failed",
                    "verification": {"hypothesis": "旧字段", "confidence": 0.9},
                }
            ],
        )


def test_observed_prefers_business_code_over_http_status() -> None:
    """HTTP 200 但业务码非 0 时，finding.actual 应取业务码而不是断言原文。"""
    case = RunIngestIn(
        run={"external_id": "RUN-1", "started_at": "2026-12-07T10:00:00+08:00"},
        cases=[
            {
                "nodeid": "tests/test_login.py::test_sms_login",
                "status": "failed",
                "error": "登录应返回业务码 0",
                "exchanges": [
                    {
                        "index": 0,
                        "method": "POST",
                        "url": "http://127.0.0.1:48080/app-api/member/auth/sms-login",
                        "status": 200,
                        "response": {
                            "headers": [],
                            "body": '{"code":500,"msg":"系统异常","data":null}',
                        },
                    }
                ],
            }
        ],
    ).cases[0]
    observed, actual = _observed(case)
    assert actual == "HTTP 200 · code 500 · 系统异常"
    assert observed == {
        "httpStatus": 200,
        "bizCode": 500,
        "bizMsg": "系统异常",
        "exchangeIndex": 0,
    }
