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


class ScenarioRef(BaseModel):
    scenario_key: str = Field(min_length=1, max_length=32)
    method: Literal[
        "contract", "data", "permission", "boundary",
        "negative", "idempotency", "consistency", "ui",
    ]
    variant: str = Field(default="", max_length=24)


class CaseBase(BaseModel):
    nodeid: str = Field(min_length=1, max_length=512)
    name: str | None = Field(default=None, max_length=255)
    file: str | None = Field(default=None, max_length=512)
    tags: list[str] = Field(default_factory=list)
    requirements: list[str] = Field(default_factory=list)
    scenarios: list[ScenarioRef] = Field(default_factory=list, max_length=8)
    scope: Literal["section", "document", "risk", "exploratory", "operation"] | None = None


class DefectCardIn(BaseModel):
    """AI 缺陷报告卡：旧取证字段会被 extra=forbid 直接 422 拒绝。"""

    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=60)
    steps: list[str] = Field(min_length=1, max_length=20)
    actual: str = Field(min_length=1, max_length=120)
    expected: str = Field(min_length=1, max_length=120)
    severity: Literal["S1", "S2", "S3", "S4"]
    environment: str | None = Field(default=None, max_length=200)
    analysis: dict | None = None


class CaseIn(CaseBase):
    framework: str = Field(default="", max_length=32)
    status: RunStatus
    duration_ms: int = Field(default=0, ge=0, le=2_147_483_647)
    error: str | None = None
    logs: list[str] = Field(default_factory=list, max_length=500)
    verification: DefectCardIn | None = None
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


class RunIngestIn(BaseModel):
    run: RunMeta
    cases: list[CaseIn] = Field(default_factory=list, max_length=50)
    ticket_id: str | None = Field(default=None, max_length=32)
    validate_only: bool = False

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
    cases: list[CatalogCaseIn] = Field(default_factory=list, max_length=50)
    mode: Literal["catalog", "claim"] = "catalog"
    ticket_id: str | None = Field(default=None, max_length=32)


class RunIngestOut(BaseModel):
    run_id: UUID
    external_id: str
    case_count: int
    exchange_count: int
    finding_count: int
    duplicate_case_count: int = 0
    rejected: list[dict] = Field(default_factory=list)
    ticket_id: str | None = None
    ticket_status: str | None = None
    rework_reasons: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class DuplicateCaseOut(BaseModel):
    nodeid: str
    existing_nodeid: str
    fingerprint: str


class CaseClaimOut(BaseModel):
    action: Literal["reuse", "new"]
    existing_nodeid: str | None = None
    match: str | None = None


class CatalogOut(BaseModel):
    case_count: int
    marker_count: int
    duplicate_count: int = 0
    duplicates: list[DuplicateCaseOut] = Field(default_factory=list)
    claims: list[CaseClaimOut] = Field(default_factory=list)
    ticket_id: str | None = None
    ticket_status: str | None = None
    run_scope: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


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
