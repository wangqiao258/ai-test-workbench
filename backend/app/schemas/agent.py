"""提示词发布相关的写入模型。"""

from typing import Any, Literal

from app.schemas.common import ApiModel


class PromptPublishIn(ApiModel):
    action: Literal["publish", "activate"]
    content: dict[str, Any] | None = None
    note: str = ""
    version: str | None = None
