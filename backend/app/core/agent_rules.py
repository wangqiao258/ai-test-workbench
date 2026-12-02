"""AI 提示词的单一事实源：默认规则、工具说明与场景模板。

提示词正文在 prompts/agent_prompts.json，随版本号一起发布；本模块只负责加载、分层与渲染。
whoami、action.detail、票据与「复制给 AI」都从这里取文本，避免多处手写漂移。
"""

import json
import re
from pathlib import Path
from string import Template

from app.core.config import get_settings
from app.core.frameworks import AD_HOC_FRAMEWORK, KNOWN_FRAMEWORKS

_CODE_PROMPTS = Path(__file__).parent / "prompts" / "agent_prompts.json"
SCENES = ("token_onboarding", "token_onboarding_assets", "finding_ticket", "defect_ticket")


def _load_prompts() -> dict:
    active = Path(get_settings().storage_dir) / "prompts" / "active.json"
    source = active if active.is_file() else _CODE_PROMPTS
    try:
        return json.loads(source.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return json.loads(_CODE_PROMPTS.read_text(encoding="utf-8"))


_PROMPTS = _load_prompts()
PROMPT_VERSION: str = _PROMPTS["version"]
MANIFEST_VERSION = "2026-12-02.1"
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
_CORE_RULES = tuple(block["text"] for block in RULE_BLOCKS if block["key"] in CORE_KEYS)


def render_prompt(scene: str, **values: object) -> str:
    return Template(_PROMPTS["scenes"][scene]).substitute(values)


def resolve_rules(custom: object) -> tuple[str, ...]:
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


def normalize_origin(value: str | None, fallback: str) -> str:
    if value:
        candidate = value.rstrip("/")
        if re.fullmatch(r"https?://[A-Za-z0-9.\-:\[\]]+", candidate):
            return candidate
    return fallback.rstrip("/")
