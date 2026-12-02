"""AI 提示词的单一事实源：默认规则、工具说明与场景模板。

提示词正文在 prompts/agent_prompts.json，随版本号一起发布；本模块只负责加载、分层与渲染。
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

_RULE_VALUES = {"frameworks": "、".join(KNOWN_FRAMEWORKS), "ad_hoc": AD_HOC_FRAMEWORK}
RULE_BLOCKS: tuple[dict[str, str], ...] = tuple(
    {**block, "text": Template(block["text"]).substitute(_RULE_VALUES)}
    for block in _PROMPTS["rules"]
)
DEFAULT_RULES: tuple[str, ...] = tuple(block["text"] for block in RULE_BLOCKS)
RULE_KEYS: frozenset[str] = frozenset(block["key"] for block in RULE_BLOCKS)
CORE_KEYS: frozenset[str] = frozenset(
    block["key"] for block in RULE_BLOCKS if block["layer"] == "core"
)
_CORE_RULES: tuple[str, ...] = tuple(
    block["text"] for block in RULE_BLOCKS if block["key"] in CORE_KEYS
)


def render_prompt(scene: str, **values: object) -> str:
    """按场景渲染提示词；所有场景共用同一份数据文件与版本号。"""
    return Template(_PROMPTS["scenes"][scene]).substitute(values)


def resolve_rules(custom: object) -> tuple[str, ...]:
    """把项目配置解析成生效规则：core 永远保留，其余支持覆盖、禁用与追加。"""
    if isinstance(custom, list):
        # 旧版自定义规则是整段替换；core 仍然保留，避免历史项目丢掉平台约束。
        return _CORE_RULES + tuple(str(item) for item in custom)
    if not isinstance(custom, dict):
        return DEFAULT_RULES
    if custom.get("mode") == "replace":
        return _CORE_RULES + tuple(str(item) for item in custom.get("rules") or [])
    disabled = set(custom.get("disabled") or [])
    overrides = custom.get("overrides") or {}
    rules = [
        overrides.get(block["key"], block["text"])
        for block in RULE_BLOCKS
        if block["key"] in CORE_KEYS or block["key"] not in disabled
    ]
    return tuple(rules) + tuple(str(item) for item in custom.get("rules") or [])


def rules_diff(before: tuple[str, ...], after: tuple[str, ...]) -> dict[str, list[str]]:
    return {
        "added": [rule for rule in after if rule not in before],
        "removed": [rule for rule in before if rule not in after],
    }


def normalize_origin(value: str | None, fallback: str) -> str:
    if value:
        candidate = value.rstrip("/")
        if re.fullmatch(r"https?://[A-Za-z0-9.\-:\[\]]+", candidate):
            return candidate
    return fallback.rstrip("/")
