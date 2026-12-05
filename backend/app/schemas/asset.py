from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, ValidationInfo, field_validator

from app.schemas.common import ApiModel

HttpMethod = Literal["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS", "TRACE"]


class RequirementIn(ApiModel):
    external_id: str = Field(min_length=1, max_length=128)
    kind: Literal["business", "risk"] | None = None
    title: str = Field(default="", max_length=255)
    content_md: str = Field(default="", max_length=1_000_000)
    updated_at: datetime | None = None

    @field_validator("updated_at")
    @classmethod
    def _require_timezone(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            raise ValueError("时间必须带时区，例如 2026-11-24T09:12:33+08:00")
        return value


class RequirementBatchIn(ApiModel):
    requirements: list[RequirementIn] = Field(default_factory=list, max_length=50)


class OperationIn(ApiModel):
    external_id: str = Field(min_length=1, max_length=128)
    method: HttpMethod
    path: str = Field(min_length=1, max_length=512)
    summary: str = Field(default="", max_length=255)
    tag: str = Field(default="", max_length=64)
    description: str = ""
    params: list[dict] = Field(default_factory=list)
    request_body: list[dict] | None = None
    responses: list[dict] = Field(default_factory=list)

    @field_validator("summary", "tag", mode="before")
    @classmethod
    def _truncate_short_columns(cls, value: object, info: ValidationInfo) -> object:
        """summary / tag 对应数据库定长列，超长时截断而不是拒绝整份文档。

        被测系统的 OpenAPI 里存在长度远超 255 的 summary（例如包含完整接口说明的
        400+ 字符描述），直接报错会让整份契约导入失败。完整原文由 description 承载。
        """
        limit = 255 if info.field_name == "summary" else 64
        if isinstance(value, str) and len(value) > limit:
            return value[:limit]
        return value


class OpenApiDocIn(ApiModel):
    external_id: str = Field(min_length=1, max_length=128)
    title: str = Field(default="", max_length=255)
    version: str = Field(default="", max_length=64)
    base_url: str = Field(default="", max_length=255)
    description: str = ""
    updated_at: datetime | None = None
    operations: list[OperationIn] = Field(default_factory=list, max_length=5000)

    @field_validator("updated_at")
    @classmethod
    def _require_timezone(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            raise ValueError("时间必须带时区，例如 2026-11-24T09:12:33+08:00")
        return value


class OpenApiBatchIn(ApiModel):
    docs: list[OpenApiDocIn] = Field(default_factory=list, max_length=20)


class OpenApiIngestOut(BaseModel):
    doc_count: int
    operation_count: int


class RequirementUpdateIn(ApiModel):
    """需求局部更新。仅修改传入的字段，external_id 不可变更。"""

    title: str | None = Field(default=None, max_length=255)
    content_md: str | None = None


class OpenApiImportIn(ApiModel):
    """接收原始 OpenAPI 3.x 文档（JSON 或 YAML 文本），由服务端解析入库。"""

    external_id: str = Field(min_length=1, max_length=128)
    content: str = Field(min_length=1)
    title: str = Field(default="", max_length=255)
    version: str = Field(default="", max_length=64)
    base_url: str = Field(default="", max_length=255)


class OpenApiDocUpdateIn(ApiModel):
    title: str | None = None
    version: str | None = None
    base_url: str | None = None
    description: str | None = None


class OperationUpdateIn(ApiModel):
    method: HttpMethod | None = None
    path: str | None = None
    summary: str | None = None
    tag: str | None = None
    description: str | None = None

    @field_validator("summary", "tag", mode="before")
    @classmethod
    def _truncate_short_columns(cls, value: object, info: ValidationInfo) -> object:
        """定长列超长时截断，避免写入数据库时报错。"""
        limit = 255 if info.field_name == "summary" else 64
        if isinstance(value, str) and len(value) > limit:
            return value[:limit]
        return value
