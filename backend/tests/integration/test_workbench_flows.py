import json
import time
from copy import deepcopy
from datetime import timedelta
from urllib.parse import parse_qs, quote, urlparse
from uuid import UUID

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api.ingest import artifacts as artifact_api
from app.core.agent_rules import MANIFEST_VERSION, PROMPT_VERSION
from app.core.config import get_settings
from app.core.security import hash_api_token
from app.core.time import utcnow
from app.db.models.case import CaseRequirementMarker
from app.db.models.ingest import IdempotencyRecord, IngestionJob
from app.db.models.review import AiTicket
from app.db.session import SessionLocal
from app.services.idempotency import begin_idempotent
from app.services.review import issue_ai_ticket
from app.services.storage import get_storage


def token_header(seed) -> dict[str, str]:
    return {"X-Project-Token": seed.token}


def jwt_header(seed, role: str = "admin") -> dict[str, str]:
    value = {
        "admin": seed.admin_jwt,
        "viewer": seed.viewer_jwt,
        "reviewer": seed.reviewer_jwt,
    }[role]
    return {"Authorization": f"Bearer {value}"}


def finding(
    external_id: str,
    nodeid: str,
    *,
    ftype: str = "flaky",
    exchange_index: int | None = None,
    evidence: list[int] | None = None,
    title: str = "集成测试发现",
) -> dict:
    item = {
        "external_id": external_id,
        "nodeid": nodeid,
        "exchange_index": exchange_index,
        "type": ftype,
        "title": title,
        "severity": "major",
        "summary": "summary",
        "root_cause": "root",
        "impact": "impact",
        "requirement_id": None,
    }
    if evidence is not None:
        item["evidence"] = evidence
    return item


def analysis(findings: list[dict]) -> dict:
    return {
        "analyzer": "integration",
        "model": "integration",
        "generated_at": "2026-11-29T10:00:00+08:00",
        "summary": "integration",
        "findings": findings,
    }


def case(nodeid: str, *, exchanges: list[dict] | None = None) -> dict:
    return {
        "nodeid": nodeid,
        "status": "failed",
        "duration_ms": 10,
        "framework": "pytest",
        "exchanges": exchanges or [],
    }


def catalog_case(
    nodeid: str,
    name: str,
    *,
    tags: list[str] | None = None,
    requirements: list[str] | None = None,
) -> dict:
    return {
        "nodeid": nodeid,
        "name": name,
        "file": nodeid.split("::")[0],
        "tags": tags or ["dedupe"],
        "requirements": requirements or ["REQ-DEDUPE"],
        "framework": "pytest",
    }


def configure_test_repo(client: TestClient, seed, url: str = "git@example.test:qa/order.git") -> None:
    response = client.patch(
        f"/api/v1/projects/{seed.project_id}",
        headers=jwt_header(seed, "admin"),
        json={"testRepoUrl": url, "testRepoRef": "main"},
    )
    assert response.status_code == 200, response.text


def catalog_source(repo: str = "git@example.test:qa/order.git") -> dict:
    return {"repo": repo, "ref": "main", "commit": "abc1234"}


def run_body(
    run_id: str,
    cases: list[dict],
    *,
    findings: list[dict] | None = None,
) -> dict:
    body = {
        "run": {
            "external_id": run_id,
            "started_at": "2026-11-29T10:00:00+08:00",
            "duration_ms": 10,
            "branch": "main",
            "commit": "integration",
            "environment": "integration",
        },
        "cases": cases,
    }
    if findings is not None:
        body["analysis"] = analysis(findings)
    return body


def upload_run(
    client: TestClient,
    seed,
    run_id: str,
    cases: list[dict],
    *,
    findings: list[dict] | None = None,
):
    return client.post(
        "/ingest/v1/runs",
        headers={**token_header(seed), "Idempotency-Key": run_id},
        json=run_body(run_id, cases, findings=findings),
    )


def test_login_uses_username(client: TestClient, seed) -> None:
    response = client.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": "AdminPass123"},
    )
    assert response.status_code == 200
    assert response.json()["user"]["username"] == "admin"


def test_secrets_are_admin_only(client: TestClient, seed) -> None:
    url = f"/api/v1/projects/{seed.project_id}/secrets/SUT_TOKEN"
    assert (
        client.put(
            url,
            headers=jwt_header(seed, "admin"),
            json={"value": "super-secret", "description": "integration"},
        ).status_code
        == 200
    )
    assert client.get(url.rsplit("/", 1)[0], headers=jwt_header(seed, "viewer")).status_code == 403
    response = client.get(url.rsplit("/", 1)[0], headers=jwt_header(seed, "admin"))
    assert response.status_code == 200
    assert response.json()[0]["value"] == "super-secret"


def test_viewer_cannot_review_but_reviewer_can(client: TestClient, seed) -> None:
    nodeid = "tests/test_review.py::test_case"
    response = upload_run(
        client,
        seed,
        "RUN-REVIEW",
        [case(nodeid)],
        findings=[
            finding("FND-REVIEW-1", nodeid),
            finding("FND-REVIEW-2", nodeid),
        ],
    )
    assert response.status_code == 200, response.text

    url = f"/api/v1/projects/{seed.project_id}/findings/FND-REVIEW-1/judge"
    assert (
        client.post(
            url,
            headers=jwt_header(seed, "viewer"),
            json={"verdict": "confirm", "note": "viewer"},
        ).status_code
        == 403
    )
    response = client.post(
        url,
        headers=jwt_header(seed, "reviewer"),
        json={"verdict": "confirm", "note": "reviewer"},
    )
    assert response.status_code == 200, response.text
    defect = response.json()["defect"]
    assert defect["id"].startswith("DEF-")

    defect_url = f"/api/v1/projects/{seed.project_id}/defects/{defect['id']}"
    assert (
        client.patch(
            defect_url,
            headers=jwt_header(seed, "viewer"),
            json={"status": "closed", "version": defect["version"]},
        ).status_code
        == 403
    )
    assert (
        client.patch(
            defect_url,
            headers=jwt_header(seed, "reviewer"),
            json={"status": "closed", "version": defect["version"]},
        ).status_code
        == 200
    )


def test_finding_ticket_roundtrip_and_scope(client: TestClient, seed) -> None:
    node_a = "tests/test_ticket.py::test_a"
    node_b = "tests/test_ticket.py::test_b"
    response = upload_run(
        client,
        seed,
        "RUN-TICKET",
        [case(node_a), case(node_b)],
        findings=[finding("FND-TICKET-1", node_a), finding("FND-TICKET-2", node_b)],
    )
    assert response.status_code == 200, response.text

    response = client.post(
        f"/api/v1/projects/{seed.project_id}/findings/FND-TICKET-1/ai-ticket",
        headers=jwt_header(seed, "admin"),
    )
    assert response.status_code == 200, response.text
    assert response.headers["x-prompt-version"] == PROMPT_VERSION
    url = response.json()["url"]
    ticket = parse_qs(urlparse(url).query)["ticket"][0]
    assert len(ticket) == 22 and len(url) < 160, url
    assert response.json()["promptVersion"] == PROMPT_VERSION
    assert "?ticket=" in response.json()["prompt"]
    assert "/whoami" not in response.json()["prompt"]

    assert client.get(url).status_code == 200
    assert client.get("/ingest/v1/findings", params={"ticket": ticket}).status_code == 403
    assert (
        client.get("/ingest/v1/findings/FND-TICKET-2", params={"ticket": ticket}).status_code
        == 403
    )
    assert (
        client.get(
            f"/ingest/v1/runs/RUN-TICKET/cases/{quote(node_a, safe='')}",
            params={"ticket": ticket},
        ).status_code
        == 200
    )
    assert (
        client.get(
            f"/ingest/v1/runs/RUN-TICKET/cases/{quote(node_b, safe='')}",
            params={"ticket": ticket},
        ).status_code
        == 403
    )


def test_ticket_diagnostics_and_whoami(client: TestClient, seed) -> None:
    """票据要能区分过期/被改写/不存在；改 1-2 个字符自动修复；whoami 接受票据。"""
    nodeid = "tests/test_ticket_diag.py::test_case"
    response = upload_run(
        client,
        seed,
        "RUN-DIAG",
        [case(nodeid)],
        findings=[finding("FND-DIAG-1", nodeid)],
    )
    assert response.status_code == 200, response.text

    response = client.post(
        f"/api/v1/projects/{seed.project_id}/findings/FND-DIAG-1/ai-ticket",
        headers=jwt_header(seed, "admin"),
    )
    assert response.status_code == 200, response.text
    ticket = parse_qs(urlparse(response.json()["url"]).query)["ticket"][0]

    whoami = client.get("/ingest/v1/whoami", params={"ticket": ticket})
    assert whoami.status_code == 200, whoami.text
    assert whoami.json()["auth"] == "ticket"
    assert whoami.json()["ticket"]["resource"] == "finding:FND-DIAG-1"
    assert whoami.json()["manifestVersion"] == MANIFEST_VERSION
    assert set(whoami.json()["layers"]) == {"platform", "workflow", "tools", "project", "scene"}
    assert whoami.json()["layers"]["scene"]["current"] == "finding_ticket"
    assert set(whoami.json()["layers"]["scene"]["available"]) == {
        "token_onboarding", "token_onboarding_assets", "finding_ticket", "defect_ticket"
    }
    assert whoami.json()["prompt"] is None
    assert client.get("/ingest/v1/whoami", headers=token_header(seed)).json()["auth"] == "token"

    prompted = client.get(
        "/ingest/v1/whoami",
        params={"include_prompt": True, "origin": "http://example.test"},
        headers=token_header(seed),
    )
    assert prompted.status_code == 200, prompted.text
    assert prompted.headers["x-prompt-version"] == PROMPT_VERSION
    assert prompted.json()["promptVersion"] == PROMPT_VERSION
    assert prompted.json()["layers"]["scene"]["current"] == "token_onboarding"
    assert prompted.json()["layers"]["platform"]
    assert seed.token in prompted.json()["prompt"]
    assert "http://example.test/ingest/v1/whoami" in prompted.json()["prompt"]

    limited = client.get("/ingest/v1/requirements/STUDY-1", params={"ticket": ticket})
    assert limited.status_code == 403
    assert limited.json()["error"]["code"] == "ticket_scope_limited"

    with SessionLocal() as db:
        expired, _ = issue_ai_ticket(
            db,
            UUID(seed.project_id),
            kind="findings",
            resource_id="FND-DIAG-1",
            run_ref="RUN-DIAG",
            nodeid=nodeid,
            ttl_minutes=-1,
        )
    failed = client.get("/ingest/v1/findings/FND-DIAG-1", params={"ticket": expired})
    assert failed.status_code == 401
    assert failed.json()["error"]["code"] == "ticket_expired"

    index = len(ticket) // 2
    flipped = "A" if ticket[index] != "A" else "B"
    repaired = f"{ticket[:index]}{flipped}{ticket[index + 1:]}"
    assert client.get("/ingest/v1/findings/FND-DIAG-1", params={"ticket": repaired}).status_code == 200

    broken = "".join(
        ("A" if char != "A" else "B") if position in {2, 7, 12, 17} else char
        for position, char in enumerate(ticket)
    )
    response = client.get("/ingest/v1/findings/FND-DIAG-1", params={"ticket": broken})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "ticket_unknown"

    response = client.get("/ingest/v1/findings/FND-DIAG-1", params={"ticket": "abc"})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "ticket_unknown"


def test_issue_ticket_purges_rows_past_retention(seed) -> None:
    """签发票据时清理超过保留期的历史行，避免过期数据无界累积。"""
    with SessionLocal() as db:
        stale, _ = issue_ai_ticket(
            db,
            UUID(seed.project_id),
            kind="findings",
            resource_id="FND-STALE-1",
            run_ref=None,
            nodeid=None,
            ttl_minutes=-60 * 24 * 8,
        )
        kept, _ = issue_ai_ticket(
            db,
            UUID(seed.project_id),
            kind="findings",
            resource_id="FND-STALE-2",
            run_ref=None,
            nodeid=None,
            ttl_minutes=-1,
        )
        assert (
            db.scalar(select(AiTicket).where(AiTicket.token_hash == hash_api_token(stale)))
            is None
        )
        assert (
            db.scalar(select(AiTicket).where(AiTicket.token_hash == hash_api_token(kept)))
            is not None
        )


def test_agent_rules_layers_preview_and_apply(client: TestClient, seed) -> None:
    """项目规则支持追加/覆盖/禁用，核心不可改，保存前可预览差异。"""
    url = f"/api/v1/projects/{seed.project_id}/agent-rules"
    current = client.get(url, headers=jwt_header(seed, "viewer"))
    assert current.status_code == 200, current.text
    platform = current.json()["platform"]
    guidance = next(rule for rule in platform if rule["layer"] == "guidance")
    core = next(rule for rule in platform if rule["layer"] == "core")

    payload = {
        "mode": "append",
        "rules": ["项目规则：每周五回归全量接口"],
        "overrides": {guidance["key"]: "项目覆盖后的描述"},
        "disabled": [],
    }
    preview = client.put(
        url,
        params={"dry_run": True},
        json=payload,
        headers=jwt_header(seed, "admin"),
    )
    assert preview.status_code == 200, preview.text
    assert "项目规则：每周五回归全量接口" in preview.json()["diff"]["added"]
    assert client.get(url, headers=jwt_header(seed)).json()["isCustom"] is False

    saved = client.put(url, json=payload, headers=jwt_header(seed, "admin"))
    assert saved.status_code == 200, saved.text
    assert saved.json()["isCustom"] is True
    assert saved.json()["mode"] == "append"

    whoami = client.get("/ingest/v1/whoami", headers=token_header(seed))
    assert "项目规则：每周五回归全量接口" in whoami.json()["rules"]
    assert "项目覆盖后的描述" in whoami.json()["rules"]
    assert whoami.json()["layers"]["project"]["mode"] == "append"

    locked = client.put(
        url,
        json={"overrides": {core["key"]: "试图覆盖"}},
        headers=jwt_header(seed, "admin"),
    )
    assert locked.status_code == 400
    assert locked.json()["error"]["code"] == "locked_rule"

    reset = client.delete(url, headers=jwt_header(seed, "admin"))
    assert reset.status_code == 200
    assert reset.json()["isCustom"] is False


def test_prompt_editor_publish_and_activate(client: TestClient, seed, tmp_path, monkeypatch) -> None:
    """在线发布提示词：校验、落版本、回滚；使用临时 storage，避免污染运行目录。"""
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path))
    get_settings.cache_clear()
    try:
        url = "/api/v1/prompts"
        current = client.get(url, headers=jwt_header(seed))
        assert current.status_code == 200, current.text
        content = deepcopy(current.json()["content"])
        content["version"] = "test-online-1"
        content["rules"][0]["text"] = "在线发布后的规则"

        published = client.put(
            url,
            json={"action": "publish", "content": content, "note": "integration"},
            headers=jwt_header(seed),
        )
        assert published.status_code == 200, published.text
        body = published.json()
        assert body["source"] == "runtime"
        assert body["content"]["rules"][0]["text"] == "在线发布后的规则"
        assert body["versions"][0]["note"] == "integration"
        version_id = body["versions"][0]["id"]

        activated = client.put(
            url,
            json={"action": "activate", "version": version_id},
            headers=jwt_header(seed),
        )
        assert activated.status_code == 200, activated.text
        assert activated.json()["version"] == "test-online-1"

        invalid = client.put(
            url,
            json={"action": "publish", "content": {"version": "x"}},
            headers=jwt_header(seed),
        )
        assert invalid.status_code == 400
    finally:
        get_settings.cache_clear()


def test_analysis_reconciliation_and_immutability(client: TestClient, seed) -> None:
    nodeid = "tests/test_reconcile.py::test_case"
    response = upload_run(
        client,
        seed,
        "RUN-RECON",
        [case(nodeid)],
        findings=[finding("FND-RECON-1", nodeid), finding("FND-RECON-2", nodeid)],
    )
    assert response.status_code == 200, response.text
    run_id = response.json()["run_id"]

    one = analysis([finding("FND-RECON-1", nodeid)])
    response = client.post(
        f"/ingest/v1/runs/{run_id}/analysis",
        headers={**token_header(seed), "Idempotency-Key": "reconcile-1"},
        json=one,
    )
    assert response.status_code == 200, response.text
    assert response.json()["finding_count"] == 1

    listing = client.get(
        f"/api/v1/projects/{seed.project_id}/findings?runId=RUN-RECON&page_size=100",
        headers=jwt_header(seed, "admin"),
    )
    assert [item["id"] for item in listing.json()["items"]] == ["FND-RECON-1"]

    judge = f"/api/v1/projects/{seed.project_id}/findings/FND-RECON-1/judge"
    assert (
        client.post(
            judge, headers=jwt_header(seed, "admin"), json={"verdict": "confirm", "note": "ok"}
        ).status_code
        == 200
    )
    response = client.post(
        f"/ingest/v1/runs/{run_id}/analysis",
        headers={**token_header(seed), "Idempotency-Key": "reconcile-2"},
        json=one,
    )
    assert response.status_code == 200, response.text

    changed = analysis([finding("FND-RECON-1", nodeid, title="被 AI 改写")])
    response = client.post(
        f"/ingest/v1/runs/{run_id}/analysis",
        headers={**token_header(seed), "Idempotency-Key": "reconcile-3"},
        json=changed,
    )
    assert response.status_code == 409, response.text

    detail = client.get("/ingest/v1/findings/FND-RECON-1", headers=token_header(seed))
    assert detail.json()["finding"]["title"] == "集成测试发现"

    response = upload_run(
        client,
        seed,
        "RUN-RECON-B",
        [case("tests/test_reconcile.py::test_other")],
        findings=[finding("FND-RECON-1", "tests/test_reconcile.py::test_other")],
    )
    assert response.status_code == 409, response.text
    runs = client.get(
        f"/api/v1/projects/{seed.project_id}/runs?page_size=100",
        headers=jwt_header(seed, "admin"),
    )
    assert all(item["externalId"] != "RUN-RECON-B" for item in runs.json()["items"])


def test_validation_and_path_specificity(client: TestClient, seed) -> None:
    response = client.post(
        "/ingest/v1/openapi",
        headers={**token_header(seed), "Idempotency-Key": "openapi-path"},
        json={
            "docs": [
                {
                    "externalId": "DOC-PATH",
                    "title": "Path",
                    "version": "v1",
                    "baseUrl": "http://127.0.0.1:9100",
                    "operations": [
                        {"externalId": "get_me", "method": "GET", "path": "/users/me"},
                        {"externalId": "get_user", "method": "GET", "path": "/users/{id}"},
                    ],
                }
            ]
        },
    )
    assert response.status_code == 200, response.text

    nodeid = "tests/test_path.py::test_me"
    exchange = {
        "index": 0,
        "method": "GET",
        "url": "http://127.0.0.1:9100/users/me",
        "status": 200,
        "request": {"headers": [], "body": None},
        "response": {"headers": [], "body": "{}"},
    }
    response = upload_run(
        client,
        seed,
        "RUN-PATH",
        [case(nodeid, exchanges=[exchange])],
        findings=[finding("FND-PATH", nodeid, ftype="contract", exchange_index=0)],
    )
    assert response.status_code == 200, response.text
    bundle = client.get("/ingest/v1/findings/FND-PATH", headers=token_header(seed))
    assert [item["id"] for item in bundle.json()["relatedOperations"]] == ["get_me"]

    duplicate = upload_run(
        client,
        seed,
        "RUN-DUP-NODE",
        [case("a::b"), case("a::b")],
    )
    assert duplicate.status_code == 422, duplicate.text

    response = upload_run(
        client,
        seed,
        "RUN-DUP-FINDING",
        [case("c::d")],
        findings=[finding("FND-DUP", "c::d"), finding("FND-DUP", "c::d")],
    )
    assert response.status_code == 422, response.text

    response = upload_run(
        client,
        seed,
        "RUN-LONG",
        [case("e::f")],
        findings=[finding("FND-LONG", "e::f", title="T" * 300)],
    )
    assert response.status_code == 422, response.text


def exchange(index: int = 0, path: str = "/cluster") -> dict:
    return {
        "index": index,
        "method": "GET",
        "url": f"http://127.0.0.1:9100{path}",
        "status": 500,
        "request": {"headers": [], "body": None},
        "response": {"headers": [], "body": "{}"},
    }


def test_finding_cluster_regression_and_reopen(client: TestClient, seed) -> None:
    root_node = "tests/test_cluster.py::test_root"
    response = upload_run(
        client,
        seed,
        "RUN-CLUSTER-ROOT",
        [case(root_node, exchanges=[exchange()])],
        findings=[
            finding(
                "FND-CLUSTER-ROOT",
                root_node,
                ftype="spec-mismatch",
                exchange_index=0,
                evidence=[0],
                title="根因发现",
            )
        ],
    )
    assert response.status_code == 200, response.text

    bad = finding(
        "FND-CLUSTER-BAD",
        "tests/test_cluster.py::test_bad",
        ftype="regression",
        exchange_index=0,
        evidence=[0],
    )
    response = upload_run(
        client,
        seed,
        "RUN-CLUSTER-BAD",
        [case("tests/test_cluster.py::test_bad", exchanges=[exchange()])],
        findings=[bad],
    )
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "missing_related_finding"

    regression = finding(
        "FND-CLUSTER-REG",
        "tests/test_cluster.py::test_reg",
        ftype="regression",
        exchange_index=0,
        evidence=[0],
        title="回归复现",
    )
    regression["related_finding_id"] = "FND-CLUSTER-ROOT"
    response = upload_run(
        client,
        seed,
        "RUN-CLUSTER-REG",
        [case("tests/test_cluster.py::test_reg", exchanges=[exchange()])],
        findings=[regression],
    )
    assert response.status_code == 200, response.text

    listing = client.get(
        f"/api/v1/projects/{seed.project_id}/findings?page_size=100",
        headers=jwt_header(seed),
    ).json()
    assert [item["id"] for item in listing["items"]] == ["FND-CLUSTER-ROOT"]
    root = listing["items"][0]
    assert root["occurrenceCount"] == 2
    assert [item["id"] for item in root["occurrences"]] == [
        "FND-CLUSTER-ROOT",
        "FND-CLUSTER-REG",
    ]
    assert root["occurrences"][1]["status"] == "linked"

    confirm = client.post(
        f"/api/v1/projects/{seed.project_id}/findings/FND-CLUSTER-ROOT/judge",
        headers=jwt_header(seed, "reviewer"),
        json={"verdict": "confirm", "note": "确认"},
    )
    assert confirm.status_code == 200, confirm.text
    defect_id = confirm.json()["defect"]["id"]

    close = client.patch(
        f"/api/v1/projects/{seed.project_id}/defects/{defect_id}",
        headers=jwt_header(seed, "reviewer"),
        json={"status": "closed", "version": 1},
    )
    assert close.status_code == 200, close.text

    third = finding(
        "FND-CLUSTER-REG-2",
        "tests/test_cluster.py::test_reg_2",
        ftype="regression",
        exchange_index=0,
        evidence=[0],
        title="再次回归",
    )
    third["related_finding_id"] = "FND-CLUSTER-REG"
    response = upload_run(
        client,
        seed,
        "RUN-CLUSTER-REG-2",
        [case("tests/test_cluster.py::test_reg_2", exchanges=[exchange()])],
        findings=[third],
    )
    assert response.status_code == 200, response.text

    defect = client.get(
        f"/api/v1/projects/{seed.project_id}/defects/{defect_id}",
        headers=jwt_header(seed),
    )
    assert defect.status_code == 200, defect.text
    assert defect.json()["status"] == "open"

    listing = client.get(
        f"/api/v1/projects/{seed.project_id}/findings?page_size=100",
        headers=jwt_header(seed),
    ).json()
    assert listing["total"] == 1
    assert listing["items"][0]["occurrenceCount"] == 3
    assert listing["items"][0]["status"] == "confirmed"
    defects = client.get(
        f"/api/v1/projects/{seed.project_id}/defects?page_size=100",
        headers=jwt_header(seed),
    ).json()
    assert defects["total"] == 1


def test_case_fingerprint_dedupes_catalog_and_run(client: TestClient, seed) -> None:
    configure_test_repo(client, seed)
    response = client.post(
        "/ingest/v1/catalog",
        headers={**token_header(seed), "Idempotency-Key": "catalog-dedupe"},
        json={
            "source": catalog_source(),
            "cases": [
                catalog_case("tests/test_dedupe_a.py::test_login", "登录成功"),
                catalog_case("tests/test_dedupe_b.py::test_login_copy", "登录成功"),
            ],
        },
    )
    assert response.status_code == 200, response.text
    catalog = response.json()
    assert catalog["duplicate_count"] == 1
    assert catalog["duplicates"][0]["existing_nodeid"] == "tests/test_dedupe_a.py::test_login"

    cases = client.get(
        f"/api/v1/projects/{seed.project_id}/cases?page_size=100",
        headers=jwt_header(seed),
    ).json()
    assert cases["total"] == 1
    assert cases["items"][0]["nodeid"] == "tests/test_dedupe_a.py::test_login"
    assert cases["items"][0]["fingerprint"]

    duplicate_case = {
        "nodeid": "tests/test_dedupe_b.py::test_login_copy",
        "name": "登录成功",
        "file": "tests/test_dedupe_b.py",
        "tags": ["dedupe"],
        "requirements": ["REQ-DEDUPE"],
        "status": "passed",
        "duration_ms": 5,
        "framework": "pytest",
    }
    response = upload_run(
        client, seed, "RUN-DEDUPE", [duplicate_case]
    )
    assert response.status_code == 200, response.text
    assert response.json()["duplicate_case_count"] == 1
    cases = client.get(
        f"/api/v1/projects/{seed.project_id}/cases?page_size=100",
        headers=jwt_header(seed),
    ).json()
    assert cases["total"] == 1


def test_minimal_regression_payload_inherits_root(client: TestClient, seed) -> None:
    root_node = "tests/test_minimal.py::test_root"
    root = finding(
        "FND-MIN-ROOT",
        root_node,
        ftype="spec-mismatch",
        exchange_index=0,
        evidence=[0],
        title="根发现",
    )
    root.update(
        {
            "severity": "critical",
            "summary": "根摘要",
            "expected": "应返回 409",
            "actual": "实际返回 200",
            "root_cause": "根因",
            "impact": "根影响",
            "requirement_id": "REQ-MIN",
        }
    )
    response = upload_run(
        client,
        seed,
        "RUN-MIN-ROOT",
        [case(root_node, exchanges=[exchange()])],
        findings=[root],
    )
    assert response.status_code == 200, response.text

    minimal = {
        "external_id": "FND-MIN-REG",
        "nodeid": "tests/test_minimal.py::test_reg",
        "exchange_index": 0,
        "evidence": [0],
        "type": "regression",
        "related_finding_id": "FND-MIN-ROOT",
    }
    response = upload_run(
        client,
        seed,
        "RUN-MIN-REG",
        [case("tests/test_minimal.py::test_reg", exchanges=[exchange()])],
        findings=[minimal],
    )
    assert response.status_code == 200, response.text

    listing = client.get(
        f"/api/v1/projects/{seed.project_id}/findings?page_size=100",
        headers=jwt_header(seed),
    ).json()
    occurrence = listing["items"][0]["occurrences"][-1]
    assert occurrence["id"] == "FND-MIN-REG"
    assert occurrence["title"] == "根发现"
    assert occurrence["suggestedSeverity"] == "critical"
    assert occurrence["summary"] == "根摘要"
    assert occurrence["expected"] == "应返回 409"
    assert occurrence["actual"] == "实际返回 200"
    assert occurrence["rootCause"] == "根因"
    assert occurrence["impact"] == "根影响"
    assert occurrence["requirementId"] == "REQ-MIN"

    bad = {
        "external_id": "FND-MIN-BAD",
        "nodeid": "tests/test_minimal.py::test_bad",
        "exchange_index": 0,
        "evidence": [0],
        "type": "spec-mismatch",
    }
    response = upload_run(
        client,
        seed,
        "RUN-MIN-BAD",
        [case("tests/test_minimal.py::test_bad", exchanges=[exchange()])],
        findings=[bad],
    )
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "missing_title"


def test_strict_case_policy_and_claim(client: TestClient, seed) -> None:
    claim = client.post(
        "/ingest/v1/catalog",
        headers={**token_header(seed), "Idempotency-Key": "claim-strict"},
        json={
            "mode": "claim",
            "cases": [catalog_case("tests/test_strict.py::test_login", "登录成功")],
        },
    )
    assert claim.status_code == 200, claim.text
    assert claim.json()["claims"][0]["action"] == "new"
    assert claim.json()["claims"][0]["match"] == "none"

    batch = client.post(
        "/ingest/v1/catalog",
        headers={**token_header(seed), "Idempotency-Key": "claim-batch"},
        json={
            "mode": "claim",
            "cases": [
                catalog_case("tests/test_strict.py::test_a", "批量场景"),
                catalog_case("tests/test_strict.py::test_b", "批量场景"),
            ],
        },
    )
    batch_claims = batch.json()["claims"]
    assert batch_claims[0]["action"] == "new"
    assert batch_claims[1]["action"] == "reuse"
    assert batch_claims[1]["match"] == "batch"
    assert batch_claims[1]["existing_nodeid"] == "tests/test_strict.py::test_a"

    cases = client.get(
        f"/api/v1/projects/{seed.project_id}/cases?page_size=100",
        headers=jwt_header(seed),
    ).json()
    assert cases["total"] == 0

    configure_test_repo(client, seed)
    register = client.post(
        "/ingest/v1/catalog",
        headers={**token_header(seed), "Idempotency-Key": "register-strict"},
        json={
            "source": catalog_source(),
            "cases": [catalog_case("tests/test_strict.py::test_login", "登录成功")],
        },
    )
    assert register.status_code == 200, register.text

    reuse = client.post(
        "/ingest/v1/catalog",
        headers={**token_header(seed), "Idempotency-Key": "claim-reuse"},
        json={
            "mode": "claim",
            "cases": [catalog_case("tests/test_strict.py::test_login", "登录成功")],
        },
    ).json()["claims"][0]
    assert reuse["action"] == "reuse"
    assert reuse["match"] == "nodeid"

    uploaded = client.post(
        f"/api/v1/projects/{seed.project_id}/requirements",
        headers=jwt_header(seed, "admin"),
        json={"external_id": "REQ-DEDUPE", "title": "去重需求"},
    )
    assert uploaded.status_code == 200, uploaded.text
    linked = client.get(
        f"/api/v1/projects/{seed.project_id}/cases",
        params={"requirement": "REQ-DEDUPE"},
        headers=jwt_header(seed),
    ).json()
    assert linked["total"] == 1
    assert linked["items"][0]["nodeid"] == "tests/test_strict.py::test_login"
    assert linked["items"][0]["fingerprint"]

    patch = client.patch(
        f"/api/v1/projects/{seed.project_id}",
        headers=jwt_header(seed, "admin"),
        json={"casePolicy": "strict"},
    )
    assert patch.status_code == 200, patch.text
    assert patch.json()["casePolicy"] == "strict"

    unregistered = {
        "nodeid": "tests/test_strict.py::test_new",
        "name": "新场景",
        "tags": ["strict"],
        "status": "passed",
        "duration_ms": 1,
        "framework": "pytest",
    }
    response = upload_run(client, seed, "RUN-STRICT-NEW", [unregistered])
    assert response.status_code == 200, response.text
    assert response.json()["case_count"] == 0
    assert response.json()["rejected"][0]["code"] == "case_not_registered"

    duplicate = {
        "nodeid": "tests/test_strict.py::test_login_v2",
        "name": "登录成功",
        "tags": ["dedupe"],
        "status": "passed",
        "duration_ms": 1,
        "framework": "pytest",
    }
    response = upload_run(client, seed, "RUN-STRICT-DUP", [duplicate])
    assert response.status_code == 200, response.text
    assert response.json()["rejected"][0]["code"] == "duplicate_case"

    registered = {
        "nodeid": "tests/test_strict.py::test_login",
        "name": "登录成功",
        "tags": ["dedupe"],
        "status": "passed",
        "duration_ms": 1,
        "framework": "pytest",
    }
    response = upload_run(client, seed, "RUN-STRICT-OK", [registered])
    assert response.status_code == 200, response.text

    script = {
        "nodeid": "tests/test_strict.py::test_script",
        "status": "passed",
        "duration_ms": 1,
        "framework": "script",
    }
    response = upload_run(client, seed, "RUN-STRICT-SCRIPT", [script])
    assert response.status_code == 200, response.text
    assert response.json()["rejected"][0]["code"] == "script_case_not_allowed"

    mixed = upload_run(client, seed, "RUN-STRICT-MIXED", [registered, unregistered])
    assert mixed.status_code == 200, mixed.text
    assert mixed.json()["case_count"] == 1
    assert len(mixed.json()["rejected"]) == 1
    preview = client.post(
        "/ingest/v1/runs",
        headers={**token_header(seed), "Idempotency-Key": "validate-only"},
        json={"run": run_body("RUN-VALIDATE", [unregistered])["run"],
              "cases": [unregistered], "validate_only": True},
    )
    assert preview.status_code == 200, preview.text
    assert preview.json()["rejected"][0]["code"] == "case_not_registered"
    assert preview.json()["run_id"] == "00000000-0000-0000-0000-000000000000"
    runs = client.get("/ingest/v1/assets/runs", headers=token_header(seed)).json()
    assert all(item["externalId"] != "RUN-VALIDATE" for item in runs)


def test_whoami_brief_strips_layers_and_action_details(client: TestClient, seed) -> None:
    data = client.get("/ingest/v1/whoami?view=brief", headers=token_header(seed)).json()
    assert data["layers"] == {} and data["secrets"] == []
    assert "dedup" not in data
    assert data["work"] == {}
    assert all(set(action) == {"step", "method", "path", "scope"} for action in data["actions"])
    full = client.get("/ingest/v1/whoami", headers=token_header(seed)).json()
    assert all(action["detail"].endswith("?view=compact") for action in full["actions"])
    assert data["readiness"]["operations"] == 0
    assert data["readiness"]["suggested"] == ["write_openapi"]
    assert data["rulesHash"]


def test_whoami_sections_filter(client: TestClient, seed) -> None:
    data = client.get(
        "/ingest/v1/whoami?view=brief&sections=project,actions", headers=token_header(seed)
    ).json()
    assert set(data) <= {
        "project", "actions", "manifestVersion", "promptVersion", "auth", "token", "start", "docs"
    }
    assert "rules" not in data and "readiness" not in data and "rulesHash" not in data


def test_action_detail_compact_view(client: TestClient, seed) -> None:
    url = "/ingest/v1/actions/upload_run"
    full = client.get(url, headers=token_header(seed)).json()
    compact = client.get(f"{url}?view=compact", headers=token_header(seed)).json()
    assert "operation" in full and "operation" not in compact
    names = {field["name"] for field in compact["fields"]}
    assert {"run", "cases", "analysis"} <= names
    assert "run.external_id" in names and "cases.nodeid" in names
    assert len(json.dumps(compact, ensure_ascii=False).encode()) < 4096


def test_requirement_queue_returns_whole_documents(client: TestClient, seed) -> None:
    """需求以整篇文档入库，队列不再按 doc/order 标签过滤，并暴露规模字段。"""
    for external_id, title, content in (
        ("登录文档", "登录", "# 登录\n正文"),
        ("下单文档", "下单", ""),
    ):
        created = client.post(
            f"/api/v1/projects/{seed.project_id}/requirements",
            headers=jwt_header(seed, "admin"),
            json={"external_id": external_id, "title": title, "content_md": content},
        )
        assert created.status_code == 200, created.text
    queue = client.get("/ingest/v1/requirements/next", headers=token_header(seed)).json()
    assert {item["id"] for item in queue["items"]} == {"登录文档", "下单文档"}
    assert queue["total"] == 2
    login = next(item for item in queue["items"] if item["id"] == "登录文档")
    assert (login["chars"], login["lines"], login["headings"]) == (len("# 登录\n正文"), 2, 1)


def test_requirement_outline_section_and_cursor(client: TestClient, seed) -> None:
    """大纲树 + 节点读取 + 续读游标 + 大文档 full 降级。"""
    content = "# 登录\n第一段说明\n\n## 验收标准\n" + "第二段说明\n" * 1500
    response = client.post(
        f"/api/v1/projects/{seed.project_id}/requirements",
        headers=jwt_header(seed, "admin"),
        json={"external_id": "REQ-MD", "title": "登录", "content_md": content},
    )
    assert response.status_code == 200, response.text
    url = "/ingest/v1/requirements/REQ-MD"
    outline = client.get(f"{url}?mode=outline", headers=token_header(seed)).json()
    assert outline["contentMd"].splitlines()[0].startswith("0-1504 [h1] 登录")
    assert "[h2] 验收标准" in outline["contentMd"]
    assert outline["headings"] == 2 and outline["totalChars"] == len(content)
    node_key = outline["contentMd"].splitlines()[1].rsplit("#", 1)[-1].strip()
    assert len(node_key) == 12

    section = client.get(f"{url}?mode=section&line=3&limit=200", headers=token_header(seed)).json()
    assert section["path"] == ["登录", "验收标准"]
    assert section["nodeKey"] == node_key
    assert section["nodeLines"] == [3, 1504]
    assert section["truncated"] is True and section["nextLine"] == 4

    rest = client.get(
        f"{url}?mode=section&line=3&from_line={section['nextLine']}&limit=20000",
        headers=token_header(seed),
    ).json()
    assert rest["truncated"] is False and "第二段说明" in rest["contentMd"]

    first = client.get(f"{url}?mode=section&line=1&limit=200", headers=token_header(seed)).json()
    assert "第一段说明" in first["contentMd"] and "验收标准" not in first["contentMd"]

    degraded = client.get(url, headers=token_header(seed)).json()
    assert degraded["degraded"] is True and "验收标准" in degraded["contentMd"]


def test_stale_job_is_failed_on_poll(client: TestClient, seed) -> None:
    with SessionLocal() as db:
        job = IngestionJob(
            project_id=UUID(seed.project_id),
            status="running",
            endpoint="artifacts",
            updated_at=utcnow() - timedelta(minutes=11),
        )
        db.add(job)
        db.commit()
        job_id = str(job.id)

    response = client.get(f"/ingest/v1/jobs/{job_id}", headers=token_header(seed))
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "failed"
    assert response.json()["error"]


def test_idempotency_in_progress_expires(seed) -> None:
    with SessionLocal() as db:
        db.add(
            IdempotencyRecord(
                project_id=UUID(seed.project_id),
                endpoint="runs",
                idempotency_key="stale",
                request_sha256="old",
                status="in_progress",
                created_at=utcnow() - timedelta(hours=25),
            )
        )
        db.commit()

        record, replay = begin_idempotent(
            db, UUID(seed.project_id), "runs", "stale", "new-digest"
        )
        assert replay is None
        assert record is not None
        assert record.status == "in_progress"
        db.rollback()


def test_artifact_size_limit(client: TestClient, seed, monkeypatch) -> None:
    response = upload_run(
        client, seed, "RUN-SIZE", [case("tests/test_size.py::test_size")]
    )
    assert response.status_code == 200, response.text
    run_id = response.json()["run_id"]

    monkeypatch.setattr(artifact_api, "MAX_ARTIFACT_BYTES", 10)
    response = client.post(
        f"/ingest/v1/runs/{run_id}/artifacts",
        headers={**token_header(seed), "Idempotency-Key": "too-large"},
        data={"kind": "screenshot"},
        files={"file": ("x.bin", b"x" * 11, "application/octet-stream")},
    )
    assert response.status_code == 413, response.text


def test_har_with_masked_headers_is_rejected(client: TestClient, seed) -> None:
    nodeid = "tests/test_masked_har.py::test_mask"
    response = upload_run(client, seed, "RUN-HAR-MASK", [case(nodeid)])
    assert response.status_code == 200, response.text
    run_id = response.json()["run_id"]
    har = {
        "log": {
            "version": "1.2",
            "entries": [
                {
                    "request": {
                        "method": "GET",
                        "url": "https://example.com/api/orders",
                        "headers": [
                            {"name": "Authorization", "value": "Bearer ***"}
                        ],
                    },
                    "response": {"status": 200},
                }
            ],
        }
    }

    response = client.post(
        f"/ingest/v1/runs/{run_id}/artifacts",
        headers={**token_header(seed), "Idempotency-Key": "masked-har"},
        data={"kind": "har", "nodeid": nodeid},
        files={
            "file": ("masked.har", json.dumps(har).encode(), "application/json")
        },
    )
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "invalid_har"


def test_project_files_move_to_trash_then_purge(
    client: TestClient, seed, monkeypatch, tmp_path
) -> None:
    monkeypatch.setattr(get_settings(), "storage_dir", str(tmp_path))
    get_storage.cache_clear()
    try:
        artifacts = tmp_path / seed.project_id
        artifacts.mkdir(parents=True)
        (artifacts / "a.txt").write_text("artifact", encoding="utf-8")
        specs = tmp_path / "specs" / seed.project_id
        specs.mkdir(parents=True)
        (specs / "b.yaml").write_text("spec", encoding="utf-8")

        other = client.post(
            "/api/v1/projects",
            headers=jwt_header(seed, "admin"),
            json={"name": "删除后的备用项目", "entries": []},
        )
        assert other.status_code == 201, other.text
        response = client.delete(
            f"/api/v1/projects/{seed.project_id}", headers=jwt_header(seed, "admin")
        )
        assert response.status_code == 204, response.text
        assert not artifacts.exists()
        assert not specs.exists()

        trash = list((tmp_path / "_trash").iterdir())
        assert len(trash) == 1
        assert (trash[0] / "artifacts" / "a.txt").is_file()
        assert (trash[0] / "specs" / "b.yaml").is_file()

        assert get_storage().purge_expired_trash(now=time.time() + 11 * 86400) == 1
        assert not trash[0].exists()
    finally:
        get_storage.cache_clear()


def test_cross_project_isolation(client: TestClient, seed) -> None:
    nodeid = "tests/test_isolation.py::test_case"
    response = upload_run(client, seed, "RUN-ISOLATION", [case(nodeid)])
    assert response.status_code == 200, response.text

    other = client.post(
        "/api/v1/projects",
        headers=jwt_header(seed, "admin"),
        json={"name": "其它项目", "entries": []},
    )
    assert other.status_code == 201, other.text
    other_id = other.json()["id"]
    token_response = client.post(
        f"/api/v1/projects/{other_id}/tokens",
        headers=jwt_header(seed, "admin"),
        json={"name": "other", "scopes": ["runs:read"]},
    )
    assert token_response.status_code == 201, token_response.text
    other_token = token_response.json()["token"]

    response = client.get(
        f"/ingest/v1/runs/RUN-ISOLATION/cases/{quote(nodeid, safe='')}",
        headers={"X-Project-Token": other_token},
    )
    assert response.status_code == 404, response.text


def test_multi_step_evidence_chain(client: TestClient, seed) -> None:
    nodeid = "tests/test_chain.py::test_flow"
    exchanges = [
        {
            "index": index,
            "method": "GET",
            "url": f"http://127.0.0.1:9100/chain/{index}",
            "status": 200,
            "request": {"headers": [], "body": None},
            "response": {"headers": [], "body": "{}"},
        }
        for index in (0, 1)
    ]
    response = upload_run(
        client,
        seed,
        "RUN-CHAIN",
        [case(nodeid, exchanges=exchanges)],
        findings=[
            finding(
                "FND-CHAIN",
                nodeid,
                ftype="spec-mismatch",
                exchange_index=0,
                evidence=[0, 1],
            )
        ],
    )
    assert response.status_code == 200, response.text
    items = client.get(
        f"/api/v1/projects/{seed.project_id}/findings",
        headers=jwt_header(seed),
    ).json()["items"]
    target = next(item for item in items if item["id"] == "FND-CHAIN")
    assert target["evidence"] == [0, 1]

    invalid = upload_run(
        client,
        seed,
        "RUN-CHAIN-BAD",
        [case(nodeid, exchanges=exchanges)],
        findings=[
            finding(
                "FND-CHAIN-BAD",
                nodeid,
                ftype="spec-mismatch",
                exchange_index=0,
                evidence=[99],
            )
        ],
    )
    assert invalid.status_code == 422, invalid.text


def test_whoami_steps_filter(client: TestClient, seed) -> None:
    """steps 只返回指定动作，start 跟随过滤后的工作流。"""
    response = client.get(
        "/ingest/v1/whoami",
        params={"view": "brief", "steps": "requirement_detail, next_requirements"},
        headers=token_header(seed),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert [action["step"] for action in body["actions"]] == [
        "next_requirements", "requirement_detail",
    ]
    assert body["start"] == "next_requirements"
    assert body["layers"] == {}

    empty = client.get(
        "/ingest/v1/whoami", params={"steps": "unknown_step"}, headers=token_header(seed)
    ).json()
    assert empty["actions"] == [] and empty["start"] is None


def test_operation_detail_accepts_ids_with_slashes(client, seed) -> None:
    from app.db.models.asset import OpenApiDoc, Operation

    with SessionLocal() as db:
        project_id = UUID(seed.project_id)
        doc = OpenApiDoc(project_id=project_id, external_id="spec-1", title="接口文档")
        db.add(doc)
        db.flush()
        db.add(
            Operation(
                project_id=project_id,
                doc_id=doc.id,
                external_id="DELETE /admin-api/ai/api-key/delete",
                method="DELETE",
                path="/admin-api/ai/api-key/delete",
                summary="删除密钥",
                tag="ai",
            )
        )
        db.commit()

    quoted = quote("DELETE /admin-api/ai/api-key/delete", safe="/")
    response = client.get(f"/ingest/v1/operations/{quoted}", headers=token_header(seed))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["method"] == "DELETE"
    assert body["path"] == "/admin-api/ai/api-key/delete"


def test_first_project_can_be_created_without_membership(client: TestClient, seed) -> None:
    """新部署没有任何项目成员身份时，仍可在界面创建首个项目。"""
    from app.core.security import create_access_token, hash_password
    from app.db.models.identity import AppUser

    with SessionLocal() as db:
        newcomer = AppUser(
            username="newcomer",
            display_name="Newcomer",
            password_hash=hash_password("NewcomerPass123"),
        )
        db.add(newcomer)
        db.commit()
        jwt = create_access_token(newcomer.id)

    created = client.post(
        "/api/v1/projects",
        headers={"Authorization": f"Bearer {jwt}"},
        json={"name": "首个项目", "entries": []},
    )
    assert created.status_code == 201, created.text

    denied = client.post(
        "/api/v1/projects",
        headers=jwt_header(seed, "viewer"),
        json={"name": "无权限项目", "entries": []},
    )
    assert denied.status_code == 403, denied.text


def test_last_project_can_be_deleted_then_recreated(
    client: TestClient, seed, monkeypatch, tmp_path
) -> None:
    """删除唯一参与的项目后仍可重新创建，不再被 last_project 拦截。"""
    monkeypatch.setattr(get_settings(), "storage_dir", str(tmp_path))
    get_storage.cache_clear()
    try:
        deleted = client.delete(
            f"/api/v1/projects/{seed.project_id}", headers=jwt_header(seed, "admin")
        )
        assert deleted.status_code == 204, deleted.text

        listed = client.get("/api/v1/projects", headers=jwt_header(seed, "admin"))
        assert listed.status_code == 200, listed.text
        assert listed.json() == []

        recreated = client.post(
            "/api/v1/projects",
            headers=jwt_header(seed, "admin"),
            json={"name": "重建项目", "entries": []},
        )
        assert recreated.status_code == 201, recreated.text
    finally:
        get_storage.cache_clear()


def test_requirement_outline_level_and_cursor(client: TestClient, seed) -> None:
    """大纲带节点 key，level 可只看粗树，from_line 可续读。"""
    created = client.post(
        f"/api/v1/projects/{seed.project_id}/requirements",
        headers=jwt_header(seed, "admin"),
        json={
            "external_id": "REQ-OUTLINE",
            "title": "登录",
            "content_md": "# 登录\n第一段\n\n## 验收标准\n第二段\n",
        },
    )
    assert created.status_code == 200, created.text
    url = "/ingest/v1/requirements/REQ-OUTLINE"
    outline = client.get(f"{url}?mode=outline", headers=token_header(seed)).json()
    lines = outline["contentMd"].splitlines()
    assert len(lines) == 2
    assert "#" in lines[0] and "#" in lines[1]

    coarse = client.get(f"{url}?mode=outline&level=1", headers=token_header(seed)).json()
    assert len(coarse["contentMd"].splitlines()) == 1
    rest = client.get(
        f"{url}?mode=outline&from_line=3",
        headers=token_header(seed),
    ).json()
    assert rest["contentMd"].startswith("3-")


def test_catalog_rejects_missing_or_mismatched_source(client: TestClient, seed) -> None:
    """catalog 登记必须带 source，且 repo 要与项目测试仓库一致。"""
    case = catalog_case("tests/test_source.py::test_login", "登录成功")
    missing = client.post(
        "/ingest/v1/catalog",
        headers={**token_header(seed), "Idempotency-Key": "source-missing"},
        json={"cases": [case]},
    )
    assert missing.status_code == 422, missing.text

    configure_test_repo(client, seed)
    mismatch = client.post(
        "/ingest/v1/catalog",
        headers={**token_header(seed), "Idempotency-Key": "source-mismatch"},
        json={"source": catalog_source("git@example.test:other/repo.git"), "cases": [case]},
    )
    assert mismatch.status_code == 422, mismatch.text

    accepted = client.post(
        "/ingest/v1/catalog",
        headers={**token_header(seed), "Idempotency-Key": "source-ok"},
        json={"source": catalog_source("https://example.test/qa/order.git"), "cases": [case]},
    )
    assert accepted.status_code == 200, accepted.text


def test_catalog_links_case_to_requirement_section(client: TestClient, seed) -> None:
    configure_test_repo(client, seed)
    content = "# 登录\n## 密码登录\n正文\n## 短信登录\n正文"
    created = client.post(
        f"/api/v1/projects/{seed.project_id}/requirements",
        headers=jwt_header(seed, "admin"),
        json={"external_id": "REQ-SECTION", "title": "登录", "content_md": content},
    )
    assert created.status_code == 200, created.text
    outline = client.get(
        "/ingest/v1/requirements/REQ-SECTION?mode=outline",
        headers=token_header(seed),
    ).json()
    key = outline["contentMd"].splitlines()[1].rsplit("#", 1)[-1].strip()

    response = client.post(
        "/ingest/v1/catalog",
        headers={**token_header(seed), "Idempotency-Key": "section-link"},
        json={
            "source": catalog_source(),
            "cases": [
                catalog_case(
                    "tests/test_section.py::test_pwd",
                    "密码登录",
                    requirements=[f"REQ-SECTION#{key}"],
                )
            ],
        },
    )
    assert response.status_code == 200, response.text
    with SessionLocal() as db:
        marker = db.scalar(
            select(CaseRequirementMarker).where(
                CaseRequirementMarker.requirement_external_id == "REQ-SECTION",
                CaseRequirementMarker.section_key == key,
            )
        )
        assert marker is not None
        assert marker.section_title == "密码登录"
        assert marker.section_path == ["登录", "密码登录"]

    detail = client.get(
        "/ingest/v1/requirements/REQ-SECTION",
        headers=token_header(seed),
    ).json()
    cover = {item["title"]: item for item in detail["sections"]}
    assert cover["密码登录"]["caseCount"] == 1
    assert cover["密码登录"]["covered"] is True
    assert cover["短信登录"]["covered"] is False

    linked = client.get(
        f"/api/v1/projects/{seed.project_id}/cases",
        params={"requirement": "REQ-SECTION"},
        headers=jwt_header(seed),
    ).json()
    assert linked["total"] == 1
    assert linked["items"][0]["requirementRefs"][0]["sectionKey"] == key
    assert linked["items"][0]["requirementRefs"][0]["sectionTitle"] == "密码登录"


def test_catalog_links_case_to_multiple_sections(client: TestClient, seed) -> None:
    """一个用例可以同时关联同一文档的多个章节。"""
    configure_test_repo(client, seed)
    content = "# 登录\n## 密码登录\n正文\n## 短信登录\n正文"
    client.post(
        f"/api/v1/projects/{seed.project_id}/requirements",
        headers=jwt_header(seed, "admin"),
        json={"external_id": "REQ-MULTI", "title": "登录", "content_md": content},
    )
    outline = client.get(
        "/ingest/v1/requirements/REQ-MULTI?mode=outline",
        headers=token_header(seed),
    ).json()
    keys = [
        line.rsplit("#", 1)[-1].strip()
        for line in outline["contentMd"].splitlines()[1:]
    ]
    response = client.post(
        "/ingest/v1/catalog",
        headers={**token_header(seed), "Idempotency-Key": "section-multi"},
        json={
            "source": catalog_source(),
            "cases": [
                catalog_case(
                    "tests/test_section.py::test_both",
                    "两种登录",
                    requirements=[f"REQ-MULTI#{key}" for key in keys],
                )
            ],
        },
    )
    assert response.status_code == 200, response.text
    with SessionLocal() as db:
        markers = db.scalars(
            select(CaseRequirementMarker).where(
                CaseRequirementMarker.requirement_external_id == "REQ-MULTI"
            )
        ).all()
        assert len(markers) == 2
