"""AI 提示词的单一事实源：默认规则、工具说明与场景模板。

提示词正文在 prompts/agent_prompts.json，随版本号一起发布；本模块只负责加载、分层与渲染。
whoami、action.detail、票据与「复制给 AI」都从这里取文本，避免多处手写漂移。

兼容契约：rule key 是项目 overrides/disabled 的稳定引用，不得改名或删除；
退役的 key 需保留别名至少一版，历史存储里残留的未知 key 在读取时静默忽略。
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
MANIFEST_VERSION = "2026-12-21.1"
TOOL_RULES: dict[str, str] = _PROMPTS["tools"]

# 规则正文里允许出现的 Template 占位符；`{tavern.env_vars.KEY}` 是单花括号，不属于 Template。
RULE_TEMPLATE_NAMES: frozenset[str] = frozenset({"frameworks", "ad_hoc"})
_RULE_VALUES = {"frameworks": "、".join(KNOWN_FRAMEWORKS), "ad_hoc": AD_HOC_FRAMEWORK}


def validate_rule_text(text: str) -> None:
    """校验规则正文的占位符：只允许 ${frameworks} 与 ${ad_hoc}，不合法抛 ValueError。

    发布校验与导入时都调用这里：坏占位符若进入运行时会让 Template 渲染崩溃。
    """
    if not isinstance(text, str):
        raise ValueError("规则正文必须是字符串")
    template = Template(text)
    names: set[str] = set()
    for match in template.pattern.finditer(text):
        if match.group("invalid") is not None:
            raise ValueError("规则包含非法的 $ 占位符语法，字面量 $ 请写成 $$")
        name = match.group("named") or match.group("braced")
        if name:
            names.add(name)
    unknown = names - RULE_TEMPLATE_NAMES
    if unknown:
        raise ValueError(f"规则包含不支持的占位符: {', '.join(sorted(unknown))}")
    try:
        template.substitute({name: "x" for name in RULE_TEMPLATE_NAMES})
    except (KeyError, ValueError) as exc:
        raise ValueError(f"规则占位符不合法: {exc}") from exc


def _render_rule_text(text: object) -> str:
    validate_rule_text(text)
    assert isinstance(text, str)
    return Template(text).substitute(_RULE_VALUES)


RULE_BLOCKS: tuple[dict[str, str], ...] = tuple(
    {**block, "text": _render_rule_text(block["text"])}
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


def _extra_rules(custom: dict) -> tuple[str, ...]:
    extra = custom.get("rules")
    if not isinstance(extra, list):
        return ()
    return tuple(str(item) for item in extra)


def resolve_rules(custom: object) -> tuple[str, ...]:
    if isinstance(custom, list):
        # 旧版自定义规则是整段替换；core 仍然保留，避免历史项目丢掉平台约束。
        return _CORE_RULES + tuple(str(item) for item in custom)
    if not isinstance(custom, dict):
        return DEFAULT_RULES
    extra = _extra_rules(custom)
    if custom.get("mode") == "replace":
        return _CORE_RULES + extra
    raw_disabled = custom.get("disabled")
    disabled = (
        {key for key in raw_disabled if isinstance(key, str)}
        if isinstance(raw_disabled, (list, tuple, set, frozenset)) else set()
    )
    raw_overrides = custom.get("overrides")
    overrides = raw_overrides if isinstance(raw_overrides, dict) else {}
    rules: list[str] = []
    for block in RULE_BLOCKS:
        key = block["key"]
        if key in CORE_KEYS:
            # core 永远使用平台默认文本：历史存储里对 core 的 overrides/disabled 一律忽略。
            rules.append(block["text"])
        elif key in disabled:
            continue
        else:
            value = overrides.get(key)
            rules.append(value if isinstance(value, str) and value.strip() else block["text"])
    # 未知/已退役 key 不在 RULE_BLOCKS 中，读取时静默忽略；追加规则原样保留。
    return tuple(rules) + extra


def normalize_origin(value: str | None, fallback: str) -> str:
    if value:
        candidate = value.rstrip("/")
        if re.fullmatch(r"https?://[A-Za-z0-9.\-:\[\]]+", candidate):
            return candidate
    return fallback.rstrip("/")
