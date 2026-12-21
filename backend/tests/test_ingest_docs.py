from fastapi.testclient import TestClient

from app.api.ingest.actions import _fields
from app.main import app


def test_filtered_ingest_spec_only_contains_ingest_paths() -> None:
    with TestClient(app) as client:
        response = client.get("/ingest/openapi.json")
    assert response.status_code == 200
    spec = response.json()
    assert spec["paths"]
    assert all(path.startswith("/ingest/") for path in spec["paths"])
    assert "/api/v1/projects" not in spec["paths"]
    scheme = spec["components"]["securitySchemes"]["ProjectToken"]
    assert scheme["type"] == "apiKey"
    assert scheme["in"] == "header"
    assert scheme["name"] == "X-Project-Token"


def test_ingest_routes_declare_project_token_security() -> None:
    with TestClient(app) as client:
        spec = client.get("/ingest/openapi.json").json()
    security = spec["paths"]["/ingest/v1/specs"]["post"].get("security")
    assert security == [{"ProjectToken": []}]


def test_ingest_spec_carries_examples() -> None:
    with TestClient(app) as client:
        spec = client.get("/ingest/openapi.json").json()
    schemas = spec["components"]["schemas"]
    assert schemas["SpecUploadIn"]["examples"]
    assert "ticket_id" in schemas["RunIngestIn"]["properties"]
    assert "analysis" not in schemas["RunIngestIn"]["properties"]


def test_ingest_swagger_page() -> None:
    with TestClient(app) as client:
        response = client.get("/ingest/docs")
    assert response.status_code == 200
    assert "/ingest/openapi.json" in response.text


def test_ingest_field_descriptions_carry_contract_limits() -> None:
    with TestClient(app) as client:
        spec = client.get("/ingest/openapi.json").json()
    schemas = spec["components"]["schemas"]
    card = schemas["DefectCardIn"]["properties"]
    assert "60" in card["title"]["description"]
    assert "20" in card["steps"]["description"]
    assert "120" in card["actual"]["description"]
    rework = schemas["RunIngestOut"]["properties"]["rework_reasons"]["description"]
    for code in (
        "catalog_required",
        "defect_missing",
        "defect_actual_mismatch",
        "scenario_not_declared",
    ):
        assert code in rework
    assert "claim" in schemas["CatalogIn"]["properties"]["mode"]["description"]
    assert "64KB" in schemas["HttpPayload"]["properties"]["body"]["description"]
    assert "extra=forbid" in schemas["DefectCardIn"]["description"]
    assert "hypothesis" in schemas["DefectCardIn"]["description"]


def test_fields_expose_description_and_keep_existing_keys() -> None:
    fields = _fields(
        {
            "type": "object",
            "required": ["x"],
            "properties": {
                "x": {"type": "string", "description": "说明"},
                "y": {"type": "string"},
            },
        }
    )
    assert fields == [
        {"name": "x", "type": "string", "required": True, "description": "说明"},
        {"name": "y", "type": "string", "required": False},
    ]
