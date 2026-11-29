from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.frameworks import (
    AD_HOC_FRAMEWORK,
    MAX_FRAMEWORK_LENGTH,
    normalize_framework,
)

RunStatus = Literal["passed", "failed", "skipped", "error"]
Severity = Literal["blocker", "critical", "major", "minor"]
FindingType = Literal["regression", "spec-mismatch", "contract", "duplicate", "flaky"]


class HeaderItem(BaseModel):
    name: str
    value: str


class HttpPayload(BaseModel):
    headers: list[HeaderItem] = Field(default_factory=list)
    body: str | None = None


class ExchangeIn(BaseModel):
    index: int = Field(ge=0)
    method: str = Field(min_length=1, max_length=10)
    url: str = Field(min_length=1)
    status: int | None = Field(default=None, ge=-1, le=999)
    elapsed_ms: int = Field(default=0, ge=0, le=2_147_483_647)
    request: HttpPayload = Field(default_factory=HttpPayload)
    response: HttpPayload = Field(default_factory=HttpPayload)
    error: str | None = None


class CaseBase(BaseModel):
    nodeid: str = Field(min_length=1, max_length=512)
    name: str | None = Field(default=None, max_length=255)
    file: str | None = Field(default=None, max_length=512)
    tags: list[str] = Field(default_factory=list)
    requirements: list[str] = Field(default_factory=list)


class CaseIn(CaseBase):
    framework: str = Field(default="", max_length=32)
    status: RunStatus
    duration_ms: int = Field(default=0, ge=0, le=2_147_483_647)
    error: str | None = None
    logs: list[str] = Field(default_factory=list, max_length=500)
    exchanges: list[ExchangeIn] = Field(default_factory=list)

    @field_validator("framework")
    @classmethod
    def _validate_framework(cls, value: str) -> str:
        normalized = normalize_framework(value)
        if len(normalized) > MAX_FRAMEWORK_LENGTH:
            raise ValueError(f"framework 不能超过 {MAX_FRAMEWORK_LENGTH} 个字符")
        return normalized

    @model_validator(mode="after")
    def _unique_exchange_index(self) -> "CaseIn":
        seen: set[int] = set()
        for exchange in self.exchanges:
            if exchange.index in seen:
                raise ValueError(f"exchanges 中 index {exchange.index} 重复")
            seen.add(exchange.index)
        return self


class RunMeta(BaseModel):
    external_id: str = Field(min_length=1, max_length=128)
    started_at: datetime
    duration_ms: int = Field(default=0, ge=0, le=2_147_483_647)
    branch: str = Field(default="", max_length=120)
    commit: str = Field(default="", max_length=64)
    environment: str = Field(default="", max_length=120)

    @field_validator("started_at")
    @classmethod
    def _require_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("started_at 必须带时区，例如 2026-11-24T09:12:33+08:00")
        return value


class FindingIn(BaseModel):
    external_id: str = Field(min_length=1, max_length=128)
    nodeid: str = Field(min_length=1, max_length=512)
    exchange_index: int | None = None
    evidence: list[int] = Field(default_factory=list, max_length=20)
    type: FindingType
    title: str = Field(min_length=1, max_length=255)
    severity: Severity = "major"
    summary: str = ""
    root_cause: str = ""
    impact: str = ""
    requirement_id: str | None = Field(default=None, max_length=128)


class AnalysisIn(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "analyzer": "pytest-ai-analyzer",
                    "model": "gpt-5.1",
                    "generated_at": "2026-11-25T20:01:00+08:00",
                    "summary": "库存锁定失败时返回 500 而不是 409，属于契约偏差。",
                    "findings": [
                        {
                            "external_id": "FND-ORDER-1",
                            "nodeid": "tests/test_order.py::test_create_order",
                            "exchange_index": 0,
                            "type": "contract",
                            "title": "库存不足应返回 409",
                            "severity": "major",
                            "summary": "接口返回 500，与 OpenAPI 声明的 409 不符",
                            "root_cause": "库存服务异常未映射为业务错误码",
                            "impact": "调用方无法区分业务失败与系统故障",
                            "requirement_id": "REQ-ORDER-01",
                        }
                    ],
                }
            ]
        }
    )

    analyzer: str = Field(default="", max_length=120)
    model: str = Field(default="", max_length=120)
    generated_at: datetime
    summary: str = ""
    findings: list[FindingIn] = Field(default_factory=list)

    @field_validator("generated_at")
    @classmethod
    def _require_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("generated_at 必须带时区")
        return value

    @model_validator(mode="after")
    def _unique_findings(self) -> "AnalysisIn":
        ids = [item.external_id for item in self.findings]
        if len(ids) != len(set(ids)):
            raise ValueError("findings.external_id 不能重复")
        return self


class RunIngestIn(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "run": {
                        "external_id": "RUN-20261125-2000",
                        "started_at": "2026-11-25T20:00:00+08:00",
                        "duration_ms": 1280,
                        "branch": "main",
                        "commit": "3f2c1ab",
                        "environment": "staging",
                    },
                    "cases": [
                        {
                            "nodeid": "tests/test_order.py::test_create_order",
                            "status": "failed",
                            "duration_ms": 320,
                            "error": "assert 500 == 409",
                            "logs": ["[20:00:01] POST /orders -> 500"],
                            "tags": ["order"],
                            "requirements": ["REQ-ORDER-01"],
                            "exchanges": [
                                {
                                    "index": 0,
                                    "method": "POST",
                                    "url": "http://127.0.0.1:9100/orders",
                                    "status": 500,
                                    "elapsed_ms": 210,
                                    "request": {
                                        "headers": [
                                            {"name": "content-type", "value": "application/json"}
                                        ],
                                        "body": '{"sku": "A-1", "qty": 2}',
                                    },
                                    "response": {
                                        "headers": [],
                                        "body": '{"detail": "inventory error"}',
                                    },
                                }
                            ],
                        }
                    ],
                    "analysis": None,
                }
            ]
        }
    )

    run: RunMeta
    cases: list[CaseIn] = Field(default_factory=list)
    analysis: AnalysisIn | None = None

    @model_validator(mode="after")
    def _unique_nodeids(self) -> "RunIngestIn":
        nodeids = [case.nodeid for case in self.cases]
        if len(nodeids) != len(set(nodeids)):
            raise ValueError("cases 中 nodeid 不能重复")
        return self


class CatalogCaseIn(CaseBase):
    framework: str = Field(default="pytest", max_length=32)

    @field_validator("framework")
    @classmethod
    def _validate_framework(cls, value: str) -> str:
        normalized = normalize_framework(value) or "pytest"
        if len(normalized) > MAX_FRAMEWORK_LENGTH:
            raise ValueError(f"framework 不能超过 {MAX_FRAMEWORK_LENGTH} 个字符")
        if normalized == AD_HOC_FRAMEWORK:
            raise ValueError("临时脚本不要通过 catalog 入库，用 script 上报运行即可")
        return normalized


class CatalogSource(BaseModel):
    repo: str = Field(default="", max_length=512)
    ref: str = Field(default="", max_length=128)
    commit: str = Field(default="", max_length=64)

    @field_validator("repo", "ref", "commit")
    @classmethod
    def _strip(cls, value: str) -> str:
        return value.strip()


class CatalogIn(BaseModel):
    source: CatalogSource | None = None
    cases: list[CatalogCaseIn] = Field(default_factory=list)


class RunIngestOut(BaseModel):
    run_id: UUID
    external_id: str
    case_count: int
    exchange_count: int
    finding_count: int


class CatalogOut(BaseModel):
    case_count: int
    marker_count: int


class AnalysisOut(BaseModel):
    run_id: UUID
    finding_count: int


class ArtifactOut(BaseModel):
    id: UUID
    kind: str
    filename: str
    size_bytes: int
    sha256: str
    job_id: UUID | None = None


class JobOut(BaseModel):
    id: UUID
    status: str
    error: dict | None = None
    created_at: datetime
    updated_at: datetime
