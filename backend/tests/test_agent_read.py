from uuid import uuid4

from fastapi.testclient import TestClient

from app.core.access_log import redact_query
from app.db.models.asset import Operation
from app.db.models.run import Exchange
from app.main import app
from app.services.review import match_operation_id
from app.services.runs import exchange_detail, truncate_text


def test_agent_review_paths_are_read_only_and_token_protected() -> None:
    with TestClient(app) as client:
        spec = client.get("/ingest/openapi.json").json()

    for path in (
        "/ingest/v1/findings",
        "/ingest/v1/findings/{finding_id}",
        "/ingest/v1/defects",
        "/ingest/v1/defects/{defect_id}",
        "/ingest/v1/runs/{run_ref}/cases/{nodeid}",
        "/ingest/v1/runs/{run_ref}/cases/{nodeid}/exchanges/{index}",
    ):
        assert path in spec["paths"]
        assert set(spec["paths"][path]) == {"get"}
        assert spec["paths"][path]["get"].get("security") == [{"ProjectToken": []}]


def test_agent_body_truncation_and_raw_headers() -> None:
    assert truncate_text("abcdef", 3) == "abc\n…（已截断，原文 6 字符）"
    exchange = Exchange(
        exchange_index=0,
        method="GET",
        url="https://example.com/api",
        status_code=200,
        elapsed_ms=1,
        request_headers=[{"name": "Authorization", "value": "Bearer secret"}],
        response_headers=[],
        request_body="",
        response_body="",
    )
    detail = exchange_detail(None, exchange, 100)
    assert detail.request.headers == [{"name": "Authorization", "value": "Bearer secret"}]


def test_match_operation_id_uses_method_and_path() -> None:
    operations = [
        Operation(
            external_id="create_meeting_agenda_item",
            method="POST",
            path="/api/v3/meeting_agenda_items",
        ),
        Operation(
            external_id="get_meeting",
            method="GET",
            path="/api/v3/meetings/{id}",
        ),
    ]
    assert (
        match_operation_id(
            operations, "POST", "/api/v3/meeting_agenda_items"
        )
        == "create_meeting_agenda_item"
    )
    assert (
        match_operation_id(operations, "GET", "/api/v3/meetings/42")
        == "get_meeting"
    )
    assert match_operation_id(operations, "GET", "/api/v3/unknown") is None


def test_bundle_schema_exposes_related_operations_without_har() -> None:
    with TestClient(app) as client:
        spec = client.get("/ingest/openapi.json").json()
    properties = spec["components"]["schemas"]["FindingBundleOut"]["properties"]
    assert "har" not in properties
    assert "relatedOperations" in properties


def test_brief_bundle_drops_repeatable_evidence() -> None:
    from types import SimpleNamespace

    from app.services.agent_views import _apply_brief

    bundle = SimpleNamespace(
        finding=SimpleNamespace(occurrences=[1]),
        case=SimpleNamespace(
            logs=["line"],
            exchanges=[SimpleNamespace(status=500), SimpleNamespace(status=200)],
        ),
        operation=SimpleNamespace(
            description="doc", params=[1], request_body=[1], responses=[1]
        ),
    )
    _apply_brief(bundle)
    assert bundle.finding.occurrences == []
    assert bundle.case.logs == []
    assert [item.status for item in bundle.case.exchanges] == [500]
    assert bundle.operation.params == []
    assert bundle.operation.request_body == []
    assert bundle.operation.responses == []
    assert bundle.operation.description == ""


def test_ticket_query_is_redacted() -> None:
    assert redact_query([("ticket", "secret-ticket")]) == {"ticket": ["***"]}


def test_ai_ticket_requires_login() -> None:
    with TestClient(app) as client:
        response = client.post(
            f"/api/v1/projects/{uuid4()}/findings/FND-006/ai-ticket"
        )
    assert response.status_code == 401
