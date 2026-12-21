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
    name: str = Field(description="头名称")
    value: str = Field(description="头值")


class HttpPayload(BaseModel):
    headers: list[HeaderItem] = Field(default_factory=list, description="头列表")
    body: str | None = Field(
        default=None,
        description="原文，按原始值上传；单条 body 超过 64KB 由平台落附件",
    )


class ExchangeIn(BaseModel):
    index: int = Field(ge=0, description="交换序号，从 0 起，用例内不可重复")
    method: str = Field(min_length=1, max_length=10, description="HTTP 方法")
    url: str = Field(min_length=1, description="请求 URL")
    status: int | None = Field(default=None, ge=-1, le=999, description="HTTP 状态码，未知可省略")
    elapsed_ms: int = Field(default=0, ge=0, le=2_147_483_647, description="耗时毫秒")
    request: HttpPayload = Field(default_factory=HttpPayload, description="请求原文，不脱敏")
    response: HttpPayload = Field(default_factory=HttpPayload, description="响应原文，不脱敏")
    error: str | None = Field(default=None, description="传输错误信息，可选")


class ScenarioRef(BaseModel):
    scenario_key: str = Field(min_length=1, max_length=32, description="工单场景标识")
    method: Literal[
        "contract", "data", "permission", "boundary",
        "negative", "idempotency", "consistency", "ui",
    ] = Field(description="场景方法，须与工单声明一致")
    variant: str = Field(
        default="", max_length=24,
        description="同一格子内不可重复，重复返回 409 scenario_variant_taken",
    )


class CaseBase(BaseModel):
    nodeid: str = Field(min_length=1, max_length=512, description="用例唯一标识，同次上报不可重复")
    name: str | None = Field(default=None, max_length=255, description="用例名称，可选")
    file: str | None = Field(default=None, max_length=512, description="用例文件路径，可选")
    tags: list[str] = Field(default_factory=list, description="标签列表，可选")
    requirements: list[str] = Field(
        default_factory=list,
        description="需求 ID 列表；带工单时须含 <需求ID>#<工单章节>",
    )
    scenarios: list[ScenarioRef] = Field(
        default_factory=list, max_length=8,
        description="场景声明，最多 8 项；带工单须声明工单 scenarioKey 与 method",
    )
    scope: Literal["section", "document", "risk", "exploratory", "operation"] | None = Field(
        default=None, description="用例范围，可选"
    )


class DefectCardIn(BaseModel):
    """AI 缺陷报告卡：失败用例必填。

    extra=forbid：旧取证字段 hypothesis/control/variant/difference/confidence 会被直接 422 拒绝。
    """

    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=60, description="缺陷标题，≤60 字")
    steps: list[str] = Field(
        min_length=1, max_length=20,
        description="复现步骤 1-20 条，每条可手工执行，不要自带序号",
    )
    actual: str = Field(
        min_length=1, max_length=120,
        description="实际结果一句话，≤120 字，需含抓包业务码或错误信息",
    )
    expected: str = Field(min_length=1, max_length=120, description="预期结果一句话，≤120 字")
    severity: Literal["S1", "S2", "S3", "S4"] = Field(description="严重级别 S1-S4")
    environment: str | None = Field(default=None, max_length=200, description="环境说明，可选，≤200 字")
    analysis: dict | None = Field(default=None, description="可选，{layer, ruled_out, falsify_if}")


class CaseIn(CaseBase):
    framework: str = Field(default="", max_length=32, description="用例框架，默认 pytest")
    status: RunStatus = Field(description="执行状态")
    duration_ms: int = Field(default=0, ge=0, le=2_147_483_647, description="耗时毫秒")
    error: str | None = Field(default=None, description="错误信息，可选")
    logs: list[str] = Field(default_factory=list, max_length=500, description="日志行，最多 500 条")
    verification: DefectCardIn | None = Field(
        default=None,
        description="失败用例必填缺陷报告卡；缺卡 rework defect_missing",
    )
    exchanges: list[ExchangeIn] = Field(
        default_factory=list,
        description="证据交换，按原始值上传不要脱敏；单条 body 超过 64KB 由平台落附件",
    )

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
    external_id: str = Field(min_length=1, max_length=128, description="外部运行 ID，1-128 字")
    started_at: datetime = Field(description="必须带时区，如 2026-11-24T09:12:33+08:00")
    duration_ms: int = Field(default=0, ge=0, le=2_147_483_647, description="运行耗时毫秒")
    branch: str = Field(default="", max_length=120, description="代码分支，可选")
    commit: str = Field(default="", max_length=64, description="提交哈希，可选")
    environment: str = Field(default="", max_length=120, description="运行环境，可选")

    @field_validator("started_at")
    @classmethod
    def _require_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("started_at 必须带时区，例如 2026-11-24T09:12:33+08:00")
        return value


class RunIngestIn(BaseModel):
    run: RunMeta = Field(description="运行元信息，必填")
    cases: list[CaseIn] = Field(
        default_factory=list, max_length=50,
        description="用例结果，单次最多 50 条；失败用例必须带 verification",
    )
    ticket_id: str | None = Field(
        default=None, max_length=32,
        description="带 ticketId 时只接受 runScope 内用例，且每个用例必须带 exchanges",
    )
    validate_only: bool = Field(default=False, description="true 仅预检不落库")

    @model_validator(mode="after")
    def _unique_nodeids(self) -> "RunIngestIn":
        nodeids = [case.nodeid for case in self.cases]
        if len(nodeids) != len(set(nodeids)):
            raise ValueError("cases 中 nodeid 不能重复")
        return self


class CatalogCaseIn(CaseBase):
    framework: str = Field(
        default="pytest", max_length=32,
        description="默认 pytest；script 不允许通过 catalog 入库",
    )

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
    repo: str = Field(
        default="", max_length=512,
        description="测试仓库地址，须与项目测试仓库一致；未配置时平台拒绝",
    )
    ref: str = Field(default="", max_length=128, description="分支或标签 ref，须与项目测试仓库一致")
    commit: str = Field(default="", max_length=64, description="提交 commit，须与项目测试仓库一致")

    @field_validator("repo", "ref", "commit")
    @classmethod
    def _strip(cls, value: str) -> str:
        return value.strip()


class CatalogIn(BaseModel):
    source: CatalogSource | None = Field(default=None, description="测试仓库来源，可选")
    cases: list[CatalogCaseIn] = Field(
        default_factory=list, max_length=50,
        description="用例清单，单次最多 50 条",
    )
    mode: Literal["catalog", "claim"] = Field(
        default="catalog",
        description="claim 仅预检不落库；catalog 才登记",
    )
    ticket_id: str | None = Field(
        default=None, max_length=32,
        description=(
            "带 ticketId 时绑定工单并写入 runScope；requirements 须含 <需求ID>#<工单章节>，"
            "scenarios 须声明工单 scenarioKey 与 method"
        ),
    )


class RunIngestOut(BaseModel):
    run_id: UUID = Field(description="运行 ID")
    external_id: str = Field(description="外部运行 ID")
    case_count: int = Field(description="上报用例数")
    exchange_count: int = Field(description="证据交换数")
    finding_count: int = Field(description="发现的缺陷数")
    duplicate_case_count: int = Field(default=0, description="重复用例数")
    rejected: list[dict] = Field(default_factory=list, description="被拒绝的条目")
    ticket_id: str | None = Field(default=None, description="绑定的工单 ID")
    ticket_status: str | None = Field(default=None, description="工单状态")
    rework_reasons: list[str] = Field(
        default_factory=list,
        description=(
            "返工原因码：catalog_required、run_scope_mismatch、quota_not_met、run_before_claim、"
            "requirement_missing、requirement_changed、case_failed:<nodeid>、"
            "defect_missing:<nodeid>、defect_actual_mismatch:<nodeid>、"
            "evidence_required:<nodeid>、scenario_not_declared:<nodeid>"
        ),
    )
    warnings: list[str] = Field(default_factory=list, description="平台提示")


class DuplicateCaseOut(BaseModel):
    nodeid: str = Field(description="重复上报的 nodeid")
    existing_nodeid: str = Field(description="已存在的 nodeid")
    fingerprint: str = Field(description="用例指纹")


class CaseClaimOut(BaseModel):
    action: Literal["reuse", "new"] = Field(description="reuse 复用已有用例；new 新建用例")
    existing_nodeid: str | None = Field(default=None, description="复用时的已有 nodeid")
    match: str | None = Field(default=None, description="匹配依据，可选")


class CatalogOut(BaseModel):
    case_count: int = Field(description="本次登记用例数")
    marker_count: int = Field(description="用例标识数")
    duplicate_count: int = Field(default=0, description="重复用例数")
    duplicates: list[DuplicateCaseOut] = Field(default_factory=list, description="重复用例明细")
    claims: list[CaseClaimOut] = Field(default_factory=list, description="用例归属判定（reuse/new）")
    ticket_id: str | None = Field(default=None, description="绑定的工单 ID")
    ticket_status: str | None = Field(default=None, description="工单状态")
    run_scope: list[str] = Field(default_factory=list, description="工单 runScope 内的 nodeid 列表")
    warnings: list[str] = Field(default_factory=list, description="平台提示")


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
