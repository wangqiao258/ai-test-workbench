import json
import time
from copy import deepcopy
from datetime import timedelta
from urllib.parse import quote
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api.ingest import artifacts as artifact_api
from app.core.config import get_settings
from app.core.time import utcnow
from app.db.models.analysis import Finding
from app.db.models.asset import CaseOperationMarker
from app.db.models.case import CaseRequirementMarker
from app.db.models.case import TestCase as CaseModel
from app.db.models.ingest import IdempotencyRecord, IngestionJob
from app.db.models.run import Run, RunCase
from app.db.session import SessionLocal
from app.services.idempotency import begin_idempotent
from app.services.requirement_doc import RequirementDoc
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


def seed_finding(
    seed, run_external_id: str, nodeid: str, external_id: str, *,
    ftype: str = "flaky", title: str = "集成测试发现",
    expected: str = "", actual: str = "", root_cause: str = "",
    impact: str = "影响", severity: str = "major",
    evidence: list[int] | None = None, requirement_id: str | None = None,
    section_key: str = "", scenario_key: str = "", method: str = "",
) -> str:
    """仅用于与 finding 生成链路无关的评审测试：直接播种历史 finding。"""
    with SessionLocal() as db:
        project_id = UUID(seed.project_id)
        run = db.scalar(select(Run).where(
            Run.project_id == project_id, Run.external_id == run_external_id))
        assert run is not None
        run_case = db.scalar(select(RunCase).where(
            RunCase.run_id == run.id, RunCase.nodeid == nodeid))
        finding_id = uuid4()
        db.add(Finding(
            id=finding_id, project_id=project_id, external_id=external_id,
            run_id=run.id, run_case_id=run_case.id if run_case is not None else None,
            nodeid=nodeid, cluster_id=finding_id, is_cluster_root=True,
            status="pending", type=ftype, title=title, summary=f"{title}摘要",
            expected=expected, actual=actual, root_cause=root_cause, impact=impact,
            suggested_severity=severity,
            exchange_index=evidence[0] if evidence else None, evidence=evidence or [],
            requirement_external_id=requirement_id,
            requirement_section_key=section_key,
            scope="section" if section_key else "exploratory",
            scenario_key=scenario_key, method=method,
            expected_source="legacy", report={"version": "legacy"},
        ))
        db.commit()
        return external_id


def case(
    nodeid: str,
    *,
    exchanges: list[dict] | None = None,
    requirements: list[str] | None = None,
    scenarios: list[dict] | None = None,
    status: str = "failed",
    scope: str | None = None,
    verification: dict | None = None,
) -> dict:
    item = {
        "nodeid": nodeid,
        "status": status,
        "duration_ms": 10,
        "framework": "pytest",
        "exchanges": exchanges or [],
    }
    if requirements is not None:
        item["requirements"] = requirements
    if scenarios is not None:
        item["scenarios"] = scenarios
    if scope is not None:
        item["scope"] = scope
    if verification is not None:
        item["verification"] = verification
    return item


def catalog_case(
    nodeid: str,
    name: str,
    *,
    tags: list[str] | None = None,
    requirements: list[str] | None = None,
    scenarios: list[dict] | None = None,
    scope: str | None = None,
) -> dict:
    item = {
        "nodeid": nodeid,
        "name": name,
        "file": nodeid.split("::")[0],
        "tags": tags or ["dedupe"],
        "requirements": requirements or ["REQ-DEDUPE"],
        "framework": "pytest",
    }
    if scenarios is not None:
        item["scenarios"] = scenarios
    if scope is not None:
        item["scope"] = scope
    return item


def configure_test_repo(client: TestClient, seed, url: str = "git@example.test:qa/order.git") -> None:
    response = client.patch(
        f"/api/v1/projects/{seed.project_id}",
        headers=jwt_header(seed, "admin"),
        json={"testRepoUrl": url, "testRepoRef": "main"},
    )
    assert response.status_code == 200, response.text


def catalog_source(repo: str = "git@example.test:qa/order.git") -> dict:
    return {"repo": repo, "ref": "main", "commit": "abc1234"}


def run_body(run_id: str, cases: list[dict]) -> dict:
    return {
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


def upload_run(client: TestClient, seed, run_id: str, cases: list[dict]):
    return client.post(
        "/ingest/v1/runs",
        headers={**token_header(seed), "Idempotency-Key": run_id},
        json=run_body(run_id, cases),
    )


def ticket_nodes(ticket: dict, count: int) -> list[str]:
    return [
        f"tests/test_ticket.py::{ticket['ticketId'].lower()}_{index}"
        for index in range(count)
    ]


def catalog_ticket_cases(
    client: TestClient, seed, ticket: dict, nodes: list[str], key: str
):
    scenario = {
        "scenario_key": ticket["scenario"]["key"],
        "method": ticket["missingMethod"],
    }
    cases = [
        catalog_case(
            nodeid,
            f"{ticket['ticketId']} {nodeid.rsplit('_', 1)[-1]}",
            requirements=[f"{ticket['requirement']}#{ticket['sectionKey']}"],
            scenarios=[scenario],
        )
        for nodeid in nodes
    ]
    return client.post(
        "/ingest/v1/catalog",
        headers={**token_header(seed), "Idempotency-Key": key},
        json={"source": catalog_source(), "cases": cases, "ticket_id": ticket["ticketId"]},
    )


def run_ticket_cases(
    client: TestClient, seed, ticket: dict, nodes: list[str], *, extra: list[str] | None = None,
    label: str = "run",
):
    run_id = f"RUN-{ticket['ticketId']}-{label}"
    body = run_body(
        run_id,
        [
            case(
                nodeid,
                requirements=[f"{ticket['requirement']}#{ticket['sectionKey']}"],
                status="passed",
                exchanges=[exchange()],
            )
            for nodeid in nodes + (extra or [])
        ],
    )
    body["ticket_id"] = ticket["ticketId"]
    body["run"]["started_at"] = utcnow().isoformat()
    return client.post(
        "/ingest/v1/runs",
        headers={**token_header(seed), "Idempotency-Key": run_id},
        json=body,
    )


def accept_ticket(client: TestClient, seed, ticket: dict):
    nodes = ticket_nodes(ticket, ticket["quota"])
    response = catalog_ticket_cases(
        client, seed, ticket, nodes, f"cat-{ticket['ticketId']}-{len(nodes)}"
    )
    assert response.status_code == 200, response.text
    return run_ticket_cases(client, seed, ticket, nodes, label="accept")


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
    response = upload_run(client, seed, "RUN-REVIEW", [case(nodeid)])
    assert response.status_code == 200, response.text
    seed_finding(seed, "RUN-REVIEW", nodeid, "FND-REVIEW-1")
    seed_finding(seed, "RUN-REVIEW", nodeid, "FND-REVIEW-2")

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


def test_ai_cannot_write_findings(client: TestClient, seed) -> None:
    """AI 只能上传运行；analysis 端点和 run.analysis 载荷都不再产生 finding。"""
    nodeid = "tests/test_no_ai.py::test_case"
    response = upload_run(
        client, seed, "RUN-NO-AI", [case(nodeid, exchanges=[exchange()])]
    )
    assert response.status_code == 200, response.text
    run_id = response.json()["run_id"]
    body = {
        "generated_at": "2026-11-29T10:00:00+08:00",
        "findings": [
            {"external_id": "FND-AI", "nodeid": nodeid, "type": "contract", "title": "AI"}
        ],
    }
    response = client.post(
        f"/ingest/v1/runs/{run_id}/analysis",
        headers={**token_header(seed), "Idempotency-Key": "no-ai"},
        json=body,
    )
    assert response.status_code == 404
    listing = client.get(
        f"/api/v1/projects/{seed.project_id}/findings", headers=jwt_header(seed)
    ).json()
    assert listing["total"] == 0

    legacy = run_body("RUN-NO-AI-2", [case(nodeid)])
    legacy["analysis"] = body
    response = client.post(
        "/ingest/v1/runs",
        headers={**token_header(seed), "Idempotency-Key": "RUN-NO-AI-2"},
        json=legacy,
    )
    assert response.status_code == 200, response.text
    assert response.json()["finding_count"] == 0


def test_platform_finding_report_contract(client: TestClient, seed) -> None:
    """失败格子生成的 finding 必须带 Bug Contract v1 报告。"""
    configure_test_repo(client, seed)
    client.post(
        f"/api/v1/projects/{seed.project_id}/requirements",
        headers=jwt_header(seed, "admin"),
        json={
            "external_id": "REQ-REPORT",
            "title": "登录",
            "content_md": "# 登录\n## 密码登录\n支持账号密码登录",
        },
    )
    ticket = client.get("/ingest/v1/tickets/next", headers=token_header(seed)).json()
    nodes = ticket_nodes(ticket, 1)
    response = catalog_ticket_cases(client, seed, ticket, nodes, "cat-report")
    assert response.status_code == 200, response.text
    body = run_body("RUN-REPORT", [case(nodes[0], exchanges=[exchange()])])
    body["ticket_id"] = ticket["ticketId"]
    body["run"]["started_at"] = utcnow().isoformat()
    response = client.post(
        "/ingest/v1/runs",
        headers={**token_header(seed), "Idempotency-Key": "RUN-REPORT"},
        json=body,
    )
    assert response.status_code == 200, response.text
    assert response.json()["finding_count"] == 1

    items = client.get(
        f"/api/v1/projects/{seed.project_id}/findings", headers=jwt_header(seed)
    ).json()["items"]
    item = items[0]
    assert item["expectedSource"] == "scenario"
    assert item["report"]["version"] == "bug-contract-v1"
    assert nodes[0] in item["report"]["repro"]
    assert item["report"]["environment"]["commit"] == "integration"
    assert item["report"]["steps"] and item["report"]["signature"]
    assert item["title"].endswith(f"｜{ticket['missingMethod']}")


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
    )
    assert response.status_code == 200, response.text
    with SessionLocal() as db:
        case_id = db.scalar(select(CaseModel.id).where(CaseModel.nodeid == nodeid))
        markers = db.scalars(
            select(CaseOperationMarker).where(CaseOperationMarker.case_id == case_id)
        ).all()
        assert [item.operation_external_id for item in markers] == ["get_me"]

    duplicate = upload_run(
        client,
        seed,
        "RUN-DUP-NODE",
        [case("a::b"), case("a::b")],
    )
    assert duplicate.status_code == 422, duplicate.text


def exchange(index: int = 0, path: str = "/cluster") -> dict:
    return {
        "index": index,
        "method": "GET",
        "url": f"http://127.0.0.1:9100{path}",
        "status": 500,
        "request": {"headers": [], "body": None},
        "response": {"headers": [], "body": "{}"},
    }


def test_run_case_stores_verification_card(client: TestClient, seed) -> None:
    """失败用例的取证卡随 run 入库，并在证据详情返回。"""
    nodeid = "tests/test_verify.py::test_case"
    body = run_body("RUN-VERIFY", [case(nodeid, exchanges=[exchange()])])
    body["cases"][0]["verification"] = {
        "title": "租户隔离失效",
        "steps": ["切换 tenantId=2 查询"],
        "actual": "HTTP 500",
        "expected": "HTTP 200",
        "severity": "S2",
        "environment": "integration",
        "analysis": {"layer": "app", "ruled_out": "权限配置错误"},
    }
    response = client.post(
        "/ingest/v1/runs",
        headers={**token_header(seed), "Idempotency-Key": "RUN-VERIFY"},
        json=body,
    )
    assert response.status_code == 200, response.text
    run_id = response.json()["run_id"]
    detail = client.get(
        f"/api/v1/projects/{seed.project_id}/runs/{run_id}/cases/"
        f"{quote(nodeid, safe='')}",
        headers=jwt_header(seed),
    )
    assert detail.status_code == 200, detail.text
    card = detail.json()["verification"]
    assert card["title"] == "租户隔离失效"
    assert card["steps"] == ["切换 tenantId=2 查询"]
    assert card["severity"] == "S2"


def test_case_har_falls_back_to_exchanges(client: TestClient, seed) -> None:
    """没有原始 HAR 附件时，导出接口用已上传的 exchanges 组装 HAR。"""
    nodeid = "tests/test_har.py::test_case"
    response = upload_run(
        client, seed, "RUN-HAR", [case(nodeid, exchanges=[exchange()])]
    )
    assert response.status_code == 200, response.text
    run_id = response.json()["run_id"]
    url = (
        f"/api/v1/projects/{seed.project_id}/runs/{run_id}/cases/"
        f"{quote(nodeid, safe='')}/har"
    )
    har = client.get(url, headers=jwt_header(seed, "admin"))
    assert har.status_code == 200, har.text
    body = har.json()
    assert body["log"]["version"] == "1.2"
    assert body["log"]["entries"][0]["request"]["method"] == "GET"
    assert body["log"]["entries"][0]["response"]["status"] == 500


def test_platform_finding_clusters_and_reopens_defect(client: TestClient, seed) -> None:
    configure_test_repo(client, seed)
    client.post(
        f"/api/v1/projects/{seed.project_id}/requirements",
        headers=jwt_header(seed, "admin"),
        json={
            "external_id": "REQ-CLUSTER",
            "title": "标签",
            "content_md": "# 标签\n## 查询\n支持按名称查询",
        },
    )
    ticket = client.get("/ingest/v1/tickets/next", headers=token_header(seed)).json()
    node_a, node_b = ticket_nodes(ticket, 2)
    response = catalog_ticket_cases(client, seed, ticket, [node_a], "cat-cluster-a")
    assert response.status_code == 200, response.text

    def run_case(nodeid: str, run_id: str):
        body = run_body(run_id, [case(nodeid, exchanges=[exchange()])])
        body["ticket_id"] = ticket["ticketId"]
        body["run"]["started_at"] = utcnow().isoformat()
        return client.post(
            "/ingest/v1/runs",
            headers={**token_header(seed), "Idempotency-Key": run_id},
            json=body,
        )

    response = run_case(node_a, "RUN-CLUSTER-A")
    assert response.status_code == 200, response.text
    assert response.json()["ticket_status"] == "rework"

    items = client.get(
        f"/api/v1/projects/{seed.project_id}/findings", headers=jwt_header(seed)
    ).json()["items"]
    assert len(items) == 1
    root = items[0]
    assert root["occurrenceCount"] == 1
    assert root["report"]["version"] == "bug-contract-v1"

    confirm = client.post(
        f"/api/v1/projects/{seed.project_id}/findings/{root['id']}/judge",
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

    response = catalog_ticket_cases(client, seed, ticket, [node_b], "cat-cluster-b")
    assert response.status_code == 200, response.text
    response = run_case(node_b, "RUN-CLUSTER-B")
    assert response.status_code == 200, response.text
    assert response.json()["ticket_status"] == "rework"

    items = client.get(
        f"/api/v1/projects/{seed.project_id}/findings", headers=jwt_header(seed)
    ).json()["items"]
    assert len(items) == 1
    assert items[0]["occurrenceCount"] == 2
    assert items[0]["occurrences"][-1]["status"] == "linked"
    defect = client.get(
        f"/api/v1/projects/{seed.project_id}/defects/{defect_id}",
        headers=jwt_header(seed),
    ).json()
    assert defect["status"] == "open"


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


def test_case_search_covers_tags(client: TestClient, seed) -> None:
    """q 必须能搜到标签：标签是唯一不随文件路径漂移的检索维度。

    用例列表的搜索框一直写着「搜索用例名、nodeid、标签」，但后端只匹配
    nodeid/name/file。标签用的是连字符（class-removal），文件名用的是下划线
    （class_removal），两边对不上，用户按标签搜永远搜不到。
    """
    configure_test_repo(client, seed)
    response = client.post(
        "/ingest/v1/catalog",
        headers={**token_header(seed), "Idempotency-Key": "catalog-tags"},
        json={
            "source": catalog_source(),
            "cases": [
                catalog_case(
                    "tests/test_student.py::test_remove_student",
                    "学生从班级删除",
                    tags=["my-courses", "class-removal"],
                ),
                catalog_case(
                    "tests/test_student.py::test_readd_student",
                    "重新加入后课程数正确",
                    tags=["my-courses", "state"],
                ),
            ],
        },
    )
    assert response.status_code == 200, response.text

    def search(term: str) -> list[str]:
        listing = client.get(
            f"/api/v1/projects/{seed.project_id}/cases",
            params={"q": term, "page_size": 100},
            headers=jwt_header(seed),
        ).json()
        return sorted(item["nodeid"] for item in listing["items"])

    # 名字和 nodeid 里都没有 class-removal，只有标签里有
    assert search("class-removal") == ["tests/test_student.py::test_remove_student"]
    assert len(search("my-courses")) == 2
    # 原有三个字段的命中不能被破坏
    assert search("test_remove_student") == ["tests/test_student.py::test_remove_student"]
    assert search("学生从班级删除") == ["tests/test_student.py::test_remove_student"]
    assert search("test_student.py") == [
        "tests/test_student.py::test_readd_student",
        "tests/test_student.py::test_remove_student",
    ]


def test_failed_run_without_scenario_is_not_a_bug(client: TestClient, seed) -> None:
    """无场景归属的失败只留在 run/evidence，不生成 finding。"""
    nodeid = "tests/test_orphan.py::test_case"
    response = upload_run(
        client, seed, "RUN-ORPHAN", [case(nodeid, exchanges=[exchange()])]
    )
    assert response.status_code == 200, response.text
    assert response.json()["finding_count"] == 0
    run_id = response.json()["run_id"]
    detail = client.get(
        f"/ingest/v1/runs/{run_id}/cases/{quote(nodeid, safe='')}",
        headers=token_header(seed),
    )
    assert detail.status_code == 200, detail.text
    assert detail.json()["status"] == "failed"
    listing = client.get(
        f"/api/v1/projects/{seed.project_id}/findings", headers=jwt_header(seed)
    ).json()
    assert listing["total"] == 0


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
    assert "work" not in data and data["workTicket"] is None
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
    assert {"run", "cases", "ticket_id"} <= names
    assert "run.external_id" in names and "cases.nodeid" in names
    assert len(json.dumps(compact, ensure_ascii=False).encode()) < 4096


def test_ticket_next_returns_one_cell_and_whoami_tracks_it(client: TestClient, seed) -> None:
    """工单一次只给一个格子；同一令牌重复领取返回同一张。"""
    client.post(
        f"/api/v1/projects/{seed.project_id}/requirements",
        headers=jwt_header(seed, "admin"),
        json={
            "external_id": "REQ-TICKET-ONE",
            "title": "登录",
            "content_md": "# 登录\n## 密码登录\n支持账号密码登录",
        },
    )
    response = client.get("/ingest/v1/tickets/next", headers=token_header(seed))
    assert response.status_code == 200, response.text
    ticket = response.json()
    assert ticket["requirement"] == "REQ-TICKET-ONE"
    assert ticket["scenario"]["then"]
    assert ticket["missingMethod"] in ticket["acceptance"]["methods"]
    assert ticket["quota"] >= 1 and ticket["runScope"] == []

    again = client.get("/ingest/v1/tickets/next", headers=token_header(seed)).json()
    assert again["ticketId"] == ticket["ticketId"]

    work = client.get("/ingest/v1/whoami", headers=token_header(seed)).json()
    assert work["workTicket"]["id"] == ticket["ticketId"]
    assert "work" not in work


def test_ticket_quota_is_minimum_not_case_limit(client: TestClient, seed) -> None:
    """quota=1 只表示最低验证数；两个变体可以登记成两条用例，不强制合并。"""
    configure_test_repo(client, seed)
    client.post(
        f"/api/v1/projects/{seed.project_id}/requirements",
        headers=jwt_header(seed, "admin"),
        json={
            "external_id": "REQ-TICKET-VARIANTS",
            "title": "登录",
            "content_md": "# 登录\n## 密码登录\n支持账号密码登录",
        },
    )
    ticket = client.get("/ingest/v1/tickets/next", headers=token_header(seed)).json()
    assert ticket["quota"] == 1 and ticket["maxCases"] >= 2
    nodes = ticket_nodes(ticket, 2)
    response = catalog_ticket_cases(
        client, seed, ticket, nodes, f"cat-variants-{ticket['ticketId']}"
    )
    assert response.status_code == 200, response.text
    assert response.json()["run_scope"] == nodes

    accepted = run_ticket_cases(client, seed, ticket, nodes[:1], label="variants")
    assert accepted.json()["ticket_status"] == "accepted", accepted.text


def test_ticket_failure_creates_finding_from_scenario(client: TestClient, seed) -> None:
    """失败用例由平台生成 finding：expected 取场景 then，actual 取 run/证据。"""
    configure_test_repo(client, seed)
    client.post(
        f"/api/v1/projects/{seed.project_id}/requirements",
        headers=jwt_header(seed, "admin"),
        json={
            "external_id": "REQ-TICKET-FAIL",
            "title": "登录",
            "content_md": "# 登录\n## 密码登录\n支持账号密码登录",
        },
    )
    ticket = client.get("/ingest/v1/tickets/next", headers=token_header(seed)).json()
    nodes = ticket_nodes(ticket, ticket["quota"])
    response = catalog_ticket_cases(client, seed, ticket, nodes, "cat-fail")
    assert response.status_code == 200, response.text

    failed_body = run_body(
        "RUN-FAIL",
        [case(node, status="failed", exchanges=[exchange()]) for node in nodes],
    )
    failed_body["run"]["started_at"] = utcnow().isoformat()
    failed_body["ticket_id"] = ticket["ticketId"]
    failed = client.post(
        "/ingest/v1/runs",
        headers={**token_header(seed), "Idempotency-Key": "RUN-FAIL"},
        json=failed_body,
    )
    assert failed.status_code == 200, failed.text
    body = failed.json()
    assert body["ticket_status"] == "rework"
    assert any(reason.startswith("case_failed:") for reason in body["rework_reasons"])

    findings = client.get(
        f"/api/v1/projects/{seed.project_id}/findings", headers=jwt_header(seed)
    ).json()["items"]
    root = next(
        item for item in findings
        if item["scenarioKey"] == ticket["scenario"]["key"]
        and item["method"] == ticket["missingMethod"]
    )
    assert root["expected"] == ticket["scenario"]["then"]
    assert root["expectedSource"] == "scenario"
    assert root["actual"] == "HTTP 500" and root["evidence"] == [0]
    assert root["report"]["observed"]["httpStatus"] == 500
    assert root["summary"] == "HTTP 500"
    assert root["requirementSectionKey"] == ticket["sectionKey"]

    no_evidence_body = run_body("RUN-NO-EVIDENCE", [case(node) for node in nodes])
    no_evidence_body["run"]["started_at"] = utcnow().isoformat()
    no_evidence_body["ticket_id"] = ticket["ticketId"]
    no_evidence = client.post(
        "/ingest/v1/runs",
        headers={**token_header(seed), "Idempotency-Key": "RUN-NO-EVIDENCE"},
        json=no_evidence_body,
    )
    assert no_evidence.status_code == 200, no_evidence.text
    assert any(
        reason.startswith("evidence_required:")
        for reason in no_evidence.json()["rework_reasons"]
    )


def test_ticket_finding_uses_ai_defect_report(client: TestClient, seed) -> None:
    """AI 缺陷报告卡的标题/步骤/实际/预期/级别优先于平台默认值。"""
    configure_test_repo(client, seed)
    client.post(
        f"/api/v1/projects/{seed.project_id}/requirements",
        headers=jwt_header(seed, "admin"),
        json={
            "external_id": "REQ-DEFECT-FAIL",
            "title": "登录",
            "content_md": "# 登录\n## 密码登录\n支持账号密码登录",
        },
    )
    ticket = client.get("/ingest/v1/tickets/next", headers=token_header(seed)).json()
    nodes = ticket_nodes(ticket, ticket["quota"])
    assert catalog_ticket_cases(client, seed, ticket, nodes, "cat-defect").status_code == 200
    card = {
        "title": "登录失败：返回业务码 500",
        "steps": ["打开登录页", "提交账号密码"],
        "actual": "HTTP 500 · 系统异常",
        "expected": "HTTP 200 · code 0",
        "severity": "S2",
    }
    body = run_body(
        "RUN-DEFECT",
        [case(node, exchanges=[exchange()], verification=card) for node in nodes],
    )
    body["run"]["started_at"] = utcnow().isoformat()
    body["ticket_id"] = ticket["ticketId"]
    failed = client.post(
        "/ingest/v1/runs",
        headers={**token_header(seed), "Idempotency-Key": "RUN-DEFECT"},
        json=body,
    )
    assert failed.status_code == 200, failed.text
    findings = client.get(
        f"/api/v1/projects/{seed.project_id}/findings", headers=jwt_header(seed)
    ).json()["items"]
    root = next(
        item for item in findings
        if item["scenarioKey"] == ticket["scenario"]["key"]
        and item["method"] == ticket["missingMethod"]
    )
    assert root["title"] == card["title"]
    assert root["actual"] == card["actual"] and root["summary"] == card["actual"]
    assert root["expected"] == card["expected"]
    assert root["report"]["steps"] == card["steps"]
    assert root["suggestedSeverity"] == "major"

    card2 = {**card, "title": "登录失败（二次）", "actual": "HTTP 500 · 二次", "steps": ["重试登录"]}
    retry = run_body(
        "RUN-DEFECT-2",
        [case(node, exchanges=[exchange()], verification=card2) for node in nodes],
    )
    retry["run"]["started_at"] = utcnow().isoformat()
    retry["ticket_id"] = ticket["ticketId"]
    again = client.post(
        "/ingest/v1/runs",
        headers={**token_header(seed), "Idempotency-Key": "RUN-DEFECT-2"},
        json=retry,
    )
    assert again.status_code == 200, again.text
    items = client.get(
        f"/api/v1/projects/{seed.project_id}/findings", headers=jwt_header(seed)
    ).json()["items"]
    assert len(items) == 1
    assert items[0]["title"] == card2["title"]
    assert items[0]["actual"] == card2["actual"]
    assert items[0]["report"]["steps"] == card2["steps"]
    assert items[0]["runExternalId"] == "RUN-DEFECT-2"


def test_ticket_cell_loop_closes_permission_gap(client: TestClient, seed) -> None:
    """permission 格子 quota=2：少跑 rework、越界 rework、补齐后验收且不再派同格。"""
    configure_test_repo(client, seed)
    content = (
        "# 标签管理\n## 查询条件\n"
        "- 支持按名称模糊查询\n"
        "- 只能查询当前租户、未删除的标签\n"
    )
    created = client.post(
        f"/api/v1/projects/{seed.project_id}/requirements",
        headers=jwt_header(seed, "admin"),
        json={"external_id": "REQ-TICKET", "title": "标签管理", "content_md": content},
    )
    assert created.status_code == 200, created.text

    permission = None
    for _ in range(8):
        response = client.get("/ingest/v1/tickets/next", headers=token_header(seed))
        if response.status_code == 204:
            break
        assert response.status_code == 200, response.text
        ticket = response.json()
        assert ticket["requirement"] == "REQ-TICKET"
        if ticket["missingMethod"] == "permission":
            permission = ticket
            break
        accepted = accept_ticket(client, seed, ticket)
        assert accepted.json()["ticket_status"] == "accepted", accepted.text
    assert permission is not None and permission["quota"] == 2

    first = ticket_nodes(permission, 1)
    response = catalog_ticket_cases(client, seed, permission, first, "cat-perm-1")
    assert response.status_code == 200, response.text
    short = run_ticket_cases(client, seed, permission, first, label="short")
    reasons = short.json()["rework_reasons"]
    assert short.json()["ticket_status"] == "rework"
    assert "quota_not_met" in reasons

    second = ticket_nodes(permission, 2)[1:]
    response = catalog_ticket_cases(client, seed, permission, second, "cat-perm-2")
    assert response.status_code == 200, response.text
    out_of_scope = "tests/test_ticket.py::not_in_scope"
    leaked = run_ticket_cases(
        client, seed, permission, first + second, extra=[out_of_scope], label="leak"
    )
    assert leaked.json()["ticket_status"] == "rework"
    assert "run_scope_mismatch" in leaked.json()["rework_reasons"]

    accepted = run_ticket_cases(client, seed, permission, first + second, label="ok")
    assert accepted.json()["ticket_status"] == "accepted", accepted.text

    detail = client.get(
        f"/api/v1/projects/{seed.project_id}/requirements/REQ-TICKET",
        headers=jwt_header(seed, "admin"),
    ).json()
    cell = next(
        method
        for scene in detail["scenarios"] if scene["key"] == permission["scenario"]["key"]
        for method in scene["methods"] if method["method"] == "permission"
    )
    assert cell["verifiedCases"] >= 2 and cell["status"] == "verified"

    following = client.get("/ingest/v1/tickets/next", headers=token_header(seed))
    if following.status_code == 200:
        same = following.json()
        assert not (
            same["scenario"]["key"] == permission["scenario"]["key"]
            and same["missingMethod"] == "permission"
        )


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


def test_platform_finding_keeps_multi_step_evidence(client: TestClient, seed) -> None:
    configure_test_repo(client, seed)
    client.post(
        f"/api/v1/projects/{seed.project_id}/requirements",
        headers=jwt_header(seed, "admin"),
        json={
            "external_id": "REQ-CHAIN",
            "title": "流程",
            "content_md": "# 流程\n## 步骤\n支持多步骤提交",
        },
    )
    ticket = client.get("/ingest/v1/tickets/next", headers=token_header(seed)).json()
    nodeid = ticket_nodes(ticket, 1)[0]
    response = catalog_ticket_cases(client, seed, ticket, [nodeid], "cat-chain")
    assert response.status_code == 200, response.text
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
    body = run_body("RUN-CHAIN", [case(nodeid, exchanges=exchanges)])
    body["ticket_id"] = ticket["ticketId"]
    body["run"]["started_at"] = utcnow().isoformat()
    response = client.post(
        "/ingest/v1/runs",
        headers={**token_header(seed), "Idempotency-Key": "RUN-CHAIN"},
        json=body,
    )
    assert response.status_code == 200, response.text
    items = client.get(
        f"/api/v1/projects/{seed.project_id}/findings", headers=jwt_header(seed)
    ).json()["items"]
    assert items[0]["evidence"] == [0, 1]
    assert len(items[0]["report"]["steps"]) == 2


def test_whoami_steps_filter(client: TestClient, seed) -> None:
    """steps 只返回指定动作，start 跟随过滤后的工作流。"""
    response = client.get(
        "/ingest/v1/whoami",
        params={"view": "brief", "steps": "requirement_detail, next_ticket"},
        headers=token_header(seed),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert [action["step"] for action in body["actions"]] == [
        "next_ticket", "requirement_detail",
    ]
    assert body["start"] == "next_ticket"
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
        doc = RequirementDoc(content)
        assert marker.section_hash == doc.section_hash(doc.by_key[key])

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
    assert linked["items"][0]["scope"] == "section"
    assert linked["items"][0]["requirementRefs"][0]["sectionKey"] == key
    assert linked["items"][0]["requirementRefs"][0]["sectionTitle"] == "密码登录"


def test_catalog_infers_document_scope_and_rejects_unknown_section(client: TestClient, seed) -> None:
    configure_test_repo(client, seed)
    content = "# 登录\n## 密码登录\n正文"
    created = client.post(
        f"/api/v1/projects/{seed.project_id}/requirements",
        headers=jwt_header(seed, "admin"),
        json={"external_id": "REQ-SCOPE", "title": "登录", "content_md": content},
    )
    assert created.status_code == 200, created.text
    nodeid = "tests/test_scope.py::test_doc"
    response = client.post(
        "/ingest/v1/catalog",
        headers={**token_header(seed), "Idempotency-Key": "scope-doc"},
        json={
            "source": catalog_source(),
            "cases": [catalog_case(nodeid, "整篇关联", requirements=["REQ-SCOPE"])],
        },
    )
    assert response.status_code == 200, response.text
    linked = client.get(
        f"/api/v1/projects/{seed.project_id}/cases",
        params={"nodeid": nodeid},
        headers=jwt_header(seed),
    ).json()
    assert linked["items"][0]["scope"] == "document"

    response = client.post(
        "/ingest/v1/catalog",
        headers={**token_header(seed), "Idempotency-Key": "scope-bad-section"},
        json={
            "source": catalog_source(),
            "cases": [
                catalog_case(
                    "tests/test_scope.py::test_bad",
                    "坏章节",
                    requirements=["REQ-SCOPE#bad"],
                )
            ],
        },
    )
    assert response.status_code == 422, response.text
    assert "unknown_section" in response.text


def test_run_requires_evidence_for_risk_scope(client: TestClient, seed) -> None:
    nodeid = "tests/test_risk.py::test_risk"
    response = client.post(
        "/ingest/v1/runs",
        headers={**token_header(seed), "Idempotency-Key": "RUN-RISK"},
        json=run_body("RUN-RISK", [case(nodeid, requirements=["REQ-RISK"], scope="risk")]),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["case_count"] == 0
    assert body["rejected"][0]["code"] == "evidence_required"

    response = client.post(
        "/ingest/v1/runs",
        headers={**token_header(seed), "Idempotency-Key": "RUN-BAD-SCOPE"},
        json=run_body("RUN-BAD-SCOPE", [case(nodeid, requirements=["REQ-RISK"], scope="section")]),
    )
    assert response.status_code == 422, response.text
    assert "section_scope_required" in response.text


def test_risk_requirement_kind_queue_and_section_enforcement(client: TestClient, seed) -> None:
    """risk 文档独立成 kind，队列分开统计，scope=risk 只能关联风险章节。"""
    configure_test_repo(client, seed)
    client.post(
        f"/api/v1/projects/{seed.project_id}/requirements",
        headers=jwt_header(seed, "admin"),
        json={"external_id": "REQ-BIZ-KIND", "title": "业务", "content_md": "# 业务\n## 登录\n正文"},
    )
    created = client.post(
        f"/api/v1/projects/{seed.project_id}/requirements",
        headers=jwt_header(seed, "admin"),
        json={
            "external_id": "REQ-RISK-KIND",
            "kind": "risk",
            "title": "安全",
            "content_md": "# 安全\n## 认证\n正文",
        },
    )
    assert created.status_code == 200, created.text
    assert created.json()["kind"] == "risk"
    biz_outline = client.get(
        "/ingest/v1/requirements/REQ-BIZ-KIND?mode=outline", headers=token_header(seed)
    ).json()
    biz_key = biz_outline["contentMd"].splitlines()[1].rsplit("#", 1)[-1].strip()
    risk_outline = client.get(
        "/ingest/v1/requirements/REQ-RISK-KIND?mode=outline", headers=token_header(seed)
    ).json()
    risk_key = risk_outline["contentMd"].splitlines()[1].rsplit("#", 1)[-1].strip()
    response = client.post(
        "/ingest/v1/catalog",
        headers={**token_header(seed), "Idempotency-Key": "risk-kind"},
        json={
            "source": catalog_source(),
            "cases": [
                catalog_case(
                    "tests/test_risk_kind.py::test_auth",
                    "认证",
                    requirements=[f"REQ-RISK-KIND#{risk_key}"],
                    scope="risk",
                )
            ],
        },
    )
    assert response.status_code == 200, response.text
    response = client.post(
        "/ingest/v1/catalog",
        headers={**token_header(seed), "Idempotency-Key": "risk-kind-bad"},
        json={
            "source": catalog_source(),
            "cases": [
                catalog_case(
                    "tests/test_risk_kind.py::test_bad",
                    "坏风险关联",
                    requirements=[f"REQ-BIZ-KIND#{biz_key}"],
                    scope="risk",
                )
            ],
        },
    )
    assert response.status_code == 422, response.text
    assert "risk_section_required" in response.text
    detail = client.get(
        f"/api/v1/projects/{seed.project_id}/requirements/REQ-RISK-KIND",
        headers=jwt_header(seed, "admin"),
    ).json()
    assert detail["kind"] == "risk"
    assert detail["scenarios"]


def test_risk_ticket_failure_creates_critical_finding(client: TestClient, seed) -> None:
    configure_test_repo(client, seed)
    client.post(
        f"/api/v1/projects/{seed.project_id}/requirements",
        headers=jwt_header(seed, "admin"),
        json={
            "external_id": "REQ-RISK-FND",
            "kind": "risk",
            "title": "安全",
            "content_md": "# 安全\n## 越权\n不得跨租户读取数据",
        },
    )
    ticket = client.get("/ingest/v1/tickets/next", headers=token_header(seed)).json()
    assert ticket["requirement"] == "REQ-RISK-FND"
    nodeid = ticket_nodes(ticket, 1)[0]
    response = catalog_ticket_cases(client, seed, ticket, [nodeid], "cat-risk-fnd")
    assert response.status_code == 200, response.text
    body = run_body("RUN-RISK-FND", [case(nodeid, exchanges=[exchange()])])
    body["ticket_id"] = ticket["ticketId"]
    body["run"]["started_at"] = utcnow().isoformat()
    response = client.post(
        "/ingest/v1/runs",
        headers={**token_header(seed), "Idempotency-Key": "RUN-RISK-FND"},
        json=body,
    )
    assert response.status_code == 200, response.text
    assert response.json()["ticket_status"] == "rework"
    items = client.get(
        f"/api/v1/projects/{seed.project_id}/findings", headers=jwt_header(seed)
    ).json()["items"]
    item = items[0]
    assert item["scope"] == "risk"
    assert item["suggestedSeverity"] == "critical"
    assert item["requirementSectionKey"] == ticket["sectionKey"]
    assert item["expected"] == ticket["scenario"]["then"]


def test_requirement_detail_exposes_scenario_method_matrix(client: TestClient, seed) -> None:
    content = (
        "# 标签管理\n## 查询条件\n"
        "- 支持按名称模糊查询\n"
        "- 只能查询当前租户、未删除的标签\n"
        "- 分页每页最多 100 条\n"
    )
    created = client.post(
        f"/api/v1/projects/{seed.project_id}/requirements",
        headers=jwt_header(seed, "admin"),
        json={"external_id": "REQ-SC", "title": "标签管理", "content_md": content},
    )
    assert created.status_code == 200, created.text
    outline = client.get(
        "/ingest/v1/requirements/REQ-SC?mode=outline", headers=token_header(seed)
    ).json()
    key = outline["contentMd"].splitlines()[1].rsplit("#", 1)[-1].strip()
    nodeid = "tests/test_scenario_matrix.py::test_query"
    # 场景/手段必须显式声明才会计入 verified；名字推断只作提示（source=inferred）。
    first = client.get(
        f"/api/v1/projects/{seed.project_id}/requirements/REQ-SC",
        headers=jwt_header(seed, "admin"),
    ).json()["scenarios"][0]
    scene_key = first["key"]
    body = run_body(
        "RUN-SC",
        [case(nodeid, requirements=[f"REQ-SC#{key}"], status="passed",
              scenarios=[{"scenario_key": scene_key, "method": "contract"}])],
    )
    body["run"]["started_at"] = utcnow().isoformat()
    response = client.post(
        "/ingest/v1/runs",
        headers={**token_header(seed), "Idempotency-Key": "RUN-SC"},
        json=body,
    )
    assert response.status_code == 200, response.text
    detail = client.get(
        f"/api/v1/projects/{seed.project_id}/requirements/REQ-SC",
        headers=jwt_header(seed, "admin"),
    ).json()
    scenarios = detail["scenarios"]
    assert scenarios
    methods = {item["method"] for scene in scenarios for item in scene["methods"]}
    assert {"contract", "data", "permission", "boundary"} <= methods
    assert any(item["verifiedCases"] >= 1 for scene in scenarios for item in scene["methods"])


def test_ticket_next_prefers_risk_scenarios(client: TestClient, seed) -> None:
    """风险场景优先派单；whoami 不再暴露全局统计，只返回当前工单。"""
    client.post(
        f"/api/v1/projects/{seed.project_id}/requirements",
        headers=jwt_header(seed, "admin"),
        json={"external_id": "REQ-BIZ-ORDER", "title": "业务", "content_md": "# 业务\n## 登录\n正文"},
    )
    client.post(
        f"/api/v1/projects/{seed.project_id}/requirements",
        headers=jwt_header(seed, "admin"),
        json={
            "external_id": "REQ-RISK-ORDER",
            "kind": "risk",
            "title": "风险",
            "content_md": "# 风险\n## 越权\n正文",
        },
    )
    response = client.get("/ingest/v1/tickets/next", headers=token_header(seed))
    assert response.status_code == 200, response.text
    ticket = response.json()
    assert ticket["requirement"] == "REQ-RISK-ORDER"
    assert ticket["missingMethod"] in {"contract", "data", "permission", "negative"}
    work = client.get("/ingest/v1/whoami", headers=token_header(seed)).json()
    assert "work" not in work
    assert work["workTicket"]["id"] == ticket["ticketId"]


def test_platform_finding_links_section_and_scenario(client: TestClient, seed) -> None:
    configure_test_repo(client, seed)
    client.post(
        f"/api/v1/projects/{seed.project_id}/requirements",
        headers=jwt_header(seed, "admin"),
        json={
            "external_id": "REQ-FSECTION",
            "title": "登录",
            "content_md": "# 登录\n## 密码登录\n支持密码登录",
        },
    )
    ticket = client.get("/ingest/v1/tickets/next", headers=token_header(seed)).json()
    nodeid = ticket_nodes(ticket, 1)[0]
    response = catalog_ticket_cases(client, seed, ticket, [nodeid], "cat-fsection")
    assert response.status_code == 200, response.text
    body = run_body("RUN-FSECTION", [case(nodeid, exchanges=[exchange()])])
    body["ticket_id"] = ticket["ticketId"]
    body["run"]["started_at"] = utcnow().isoformat()
    response = client.post(
        "/ingest/v1/runs",
        headers={**token_header(seed), "Idempotency-Key": "RUN-FSECTION"},
        json=body,
    )
    assert response.status_code == 200, response.text
    items = client.get(
        f"/api/v1/projects/{seed.project_id}/findings", headers=jwt_header(seed)
    ).json()["items"]
    item = items[0]
    assert item["requirementId"] == "REQ-FSECTION"
    assert item["requirementSectionKey"] == ticket["sectionKey"]
    assert item["scenarioKey"] == ticket["scenario"]["key"]
    assert item["method"] == ticket["missingMethod"]
    assert item["scope"] == "section"
    assert item["expected"] == ticket["scenario"]["then"]


def test_scenario_matrix_invalidates_on_section_hash_change(client: TestClient, seed) -> None:
    """章节内容变化后，已通过用例不再计入 verified。"""
    content = "# 登录\n## 密码登录\n" + "正文" * 250
    created = client.post(
        f"/api/v1/projects/{seed.project_id}/requirements",
        headers=jwt_header(seed, "admin"),
        json={"external_id": "REQ-THIN", "title": "登录", "content_md": content},
    )
    assert created.status_code == 200, created.text
    outline = client.get(
        "/ingest/v1/requirements/REQ-THIN?mode=outline", headers=token_header(seed)
    ).json()
    key = outline["contentMd"].splitlines()[1].rsplit("#", 1)[-1].strip()
    nodeid = "tests/test_thin.py::test_thin"
    # 场景 key 来自平台实时编译结果，避免自己拼错 section_title 导致对不上。
    first = client.get(
        f"/api/v1/projects/{seed.project_id}/requirements/REQ-THIN",
        headers=jwt_header(seed, "admin"),
    ).json()["scenarios"][0]
    scene_key = first["key"]

    body = {
        "run": {
            "external_id": "RUN-THIN",
            "started_at": utcnow().isoformat(),
            "duration_ms": 1,
            "branch": "main",
            "commit": "thin",
            "environment": "test",
        },
        "cases": [case(nodeid, requirements=[f"REQ-THIN#{key}"], status="passed",
                       scenarios=[{"scenario_key": scene_key, "method": "contract"}])],
    }
    response = client.post(
        "/ingest/v1/runs",
        headers={**token_header(seed), "Idempotency-Key": "RUN-THIN"},
        json=body,
    )
    assert response.status_code == 200, response.text
    url = f"/api/v1/projects/{seed.project_id}/requirements/REQ-THIN"
    detail = client.get(url, headers=jwt_header(seed, "admin")).json()
    contract = next(
        method
        for scene in detail["scenarios"] for method in scene["methods"]
        if method["method"] == "contract"
    )
    assert contract["verifiedCases"] == 1 and contract["status"] == "verified"

    updated = client.patch(
        f"/api/v1/projects/{seed.project_id}/requirements/REQ-THIN",
        headers=jwt_header(seed, "admin"),
        json={"content_md": content.replace("正文", "新正文", 1)},
    )
    assert updated.status_code == 200, updated.text
    detail = client.get(url, headers=jwt_header(seed, "admin")).json()
    contract = next(
        method
        for scene in detail["scenarios"] for method in scene["methods"]
        if method["method"] == "contract"
    )
    assert contract["verifiedCases"] == 0 and contract["status"] != "verified"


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


def test_variant_dedup_blocks_same_variant_reuse(client: TestClient, seed) -> None:
    """同一格子的同一变体只能占一条：这是替代数字上限的防刷约束。

    `test_x_1` / `test_x_2` 这类同族变种名字不同、指纹不同，
    只有变体唯一索引能拦住它们把格子刷满而覆盖并未真的变深。
    """
    configure_test_repo(client, seed)
    content = "# 登录\n## 密码登录\n" + "正文" * 250
    client.post(
        f"/api/v1/projects/{seed.project_id}/requirements",
        headers=jwt_header(seed, "admin"),
        json={"external_id": "REQ-VAR", "title": "登录", "content_md": content},
    )
    outline = client.get(
        "/ingest/v1/requirements/REQ-VAR?mode=outline", headers=token_header(seed)
    ).json()
    section_key = outline["contentMd"].splitlines()[1].rsplit("#", 1)[-1].strip()
    scene = client.get(
        f"/api/v1/projects/{seed.project_id}/requirements/REQ-VAR",
        headers=jwt_header(seed, "admin"),
    ).json()["scenarios"][0]
    scene_key = scene["key"]

    def ingest(external_id: str, nodeid: str, variant: str):
        return client.post(
            "/ingest/v1/runs",
            headers={**token_header(seed), "Idempotency-Key": external_id},
            json={
                "run": {
                    "external_id": external_id,
                    "started_at": utcnow().isoformat(),
                    "duration_ms": 1,
                    "branch": "main",
                    "commit": "var",
                    "environment": "test",
                },
                "cases": [{
                    "nodeid": nodeid, "name": nodeid.rsplit("::", 1)[-1],
                    "framework": "pytest", "status": "passed", "duration_ms": 1,
                    "requirements": [f"REQ-VAR#{section_key}"],
                    "scenarios": [{
                        "scenario_key": scene_key, "method": "contract",
                        "variant": variant,
                    }],
                }],
            },
        )

    # 第一个变体正常登记
    first = ingest("RUN-VAR-1", "tests/test_var.py::test_login_success", "success")
    assert first.status_code == 200, first.text

    # 同一变体换个名字再来 —— 必须被拒，否则 +1/+2/+3 刷单无解
    dup = ingest("RUN-VAR-2", "tests/test_var.py::test_login_success_2", "success")
    assert dup.status_code == 409, dup.text
    assert "scenario_variant_taken" in dup.text

    # 不同变体可以正常登记
    other = ingest("RUN-VAR-3", "tests/test_var.py::test_login_error_code", "error_code")
    assert other.status_code == 200, other.text

    detail = client.get(
        f"/api/v1/projects/{seed.project_id}/requirements/REQ-VAR",
        headers=jwt_header(seed, "admin"),
    ).json()
    contract = next(
        method
        for scene_item in detail["scenarios"] for method in scene_item["methods"]
        if method["method"] == "contract"
    )
    assert contract["totalCases"] == 2
    assert sorted(contract["coveredVariants"]) == ["error_code", "success"]
    assert [item["key"] for item in contract["missingVariants"]] == ["schema"]


def test_variant_rejects_unknown_key(client: TestClient, seed) -> None:
    """变体必须在词表内，否则 AI 可以自造 key 绕过去重。"""
    configure_test_repo(client, seed)
    content = "# 登录\n## 密码登录\n" + "正文" * 250
    client.post(
        f"/api/v1/projects/{seed.project_id}/requirements",
        headers=jwt_header(seed, "admin"),
        json={"external_id": "REQ-VAR2", "title": "登录", "content_md": content},
    )
    outline = client.get(
        "/ingest/v1/requirements/REQ-VAR2?mode=outline", headers=token_header(seed)
    ).json()
    section_key = outline["contentMd"].splitlines()[1].rsplit("#", 1)[-1].strip()
    scene_key = client.get(
        f"/api/v1/projects/{seed.project_id}/requirements/REQ-VAR2",
        headers=jwt_header(seed, "admin"),
    ).json()["scenarios"][0]["key"]
    response = client.post(
        "/ingest/v1/runs",
        headers={**token_header(seed), "Idempotency-Key": "RUN-VAR-BAD"},
        json={
            "run": {
                "external_id": "RUN-VAR-BAD",
                "started_at": utcnow().isoformat(),
                "duration_ms": 1,
                "branch": "main", "commit": "var", "environment": "test",
            },
            "cases": [{
                "nodeid": "tests/test_var.py::test_made_up",
                "framework": "pytest", "status": "passed", "duration_ms": 1,
                "requirements": [f"REQ-VAR2#{section_key}"],
                "scenarios": [{
                    "scenario_key": scene_key, "method": "contract",
                    "variant": "whatever_i_want_1",
                }],
            }],
        },
    )
    assert response.status_code == 422, response.text
    assert "unknown_scenario_variant" in response.text


def test_cases_expose_three_timestamps_and_sort_by_each(client: TestClient, seed) -> None:
    """用例必须暴露三个时间戳，且每个都能排序。

    三个字段来源不同，不能混为一谈：
    - firstSeenAt/lastSeenAt 是服务器时间，可靠；
    - lastRunAt 来自客户端上报的 run.started_at，可能超前于服务器时钟。
    """
    configure_test_repo(client, seed)
    for index, nodeid in enumerate(["tests/test_t.py::test_b", "tests/test_t.py::test_a"]):
        body = {
            "run": {
                "external_id": f"RUN-TS-{index}",
                "started_at": utcnow().isoformat(),
                "duration_ms": 1,
                "branch": "main", "commit": "ts", "environment": "test",
            },
            "cases": [{
                "nodeid": nodeid, "name": nodeid.rsplit("::", 1)[-1],
                "framework": "pytest", "status": "passed", "duration_ms": 1,
            }],
        }
        response = client.post(
            "/ingest/v1/runs",
            headers={**token_header(seed), "Idempotency-Key": f"RUN-TS-{index}"},
            json=body,
        )
        assert response.status_code == 200, response.text

    url = f"/api/v1/projects/{seed.project_id}/cases?page_size=100"
    items = client.get(url, headers=jwt_header(seed)).json()["items"]
    assert len(items) == 2
    for item in items:
        assert item["firstSeenAt"] and item["lastSeenAt"] and item["lastRunAt"]

    # 每个排序值都要被接受，且返回同一批用例（顺序可不同）
    for sort in ("created", "seen", "recent", "default"):
        response = client.get(f"{url}&sort={sort}", headers=jwt_header(seed))
        assert response.status_code == 200, response.text
        assert len(response.json()["items"]) == 2

    # 非法排序值必须被拒绝，而不是静默回退
    bad = client.get(f"{url}&sort=whatever", headers=jwt_header(seed))
    assert bad.status_code == 422, bad.text
