"""AI 提示词的单一事实源：默认规则、工具说明与场景模板。

提示词正文在 prompts/agent_prompts.json，随版本号一起发布；本模块只负责加载与渲染。
whoami、action.detail、票据与「复制给 AI」都从这里取文本，避免多处手写漂移。
"""

import json
import re
from pathlib import Path
from string import Template

from app.core.frameworks import AD_HOC_FRAMEWORK, KNOWN_FRAMEWORKS

_PROMPTS = json.loads(
    (Path(__file__).parent / "prompts" / "agent_prompts.json").read_text(encoding="utf-8")
)
PROMPT_VERSION: str = _PROMPTS["version"]
TOOL_RULES: dict[str, str] = _PROMPTS["tools"]

DEFAULT_RULES: tuple[str, ...] = tuple(
    Template(text).substitute(
        frameworks="、".join(KNOWN_FRAMEWORKS), ad_hoc=AD_HOC_FRAMEWORK
    )
    for text in _PROMPTS["rules"]
)


def render_prompt(scene: str, **values: object) -> str:
    """按场景渲染提示词；所有场景共用同一份数据文件与版本号。"""
    return Template(_PROMPTS["scenes"][scene]).substitute(values)


def scope_advice(scopes: list[str] | tuple[str, ...]) -> str:
    """按令牌权限选择接入建议，避免前端再写一套 scope 判断。"""
    if scopes and all(scope.startswith("assets:") for scope in scopes):
        return (
            "这是资产令牌：只做需求/OpenAPI/接口检索，不要读取运行、发现、缺陷，"
            "不要上传运行或分析，不要读取测试凭据。"
        )
    return "只执行 scopes 覆盖的动作，无权限的直接跳过。"


def normalize_origin(value: str | None, fallback: str) -> str:
    """提示词里的公开地址只接受纯 origin，避免把任意文本拼进可复制指令。"""
    if value:
        candidate = value.rstrip("/")
        if re.fullmatch(r"https?://[A-Za-z0-9.\-:\[\]]+", candidate):
            return candidate
    return fallback.rstrip("/")
