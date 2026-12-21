"""平台接入契约（core）与可关闭指导（guidance）的数据契约测试。

提示词分两层：core 是平台接入契约，项目不可覆盖、不可禁用；guidance 是可按项目关闭的
测试方法论与框架技巧。本文件锁住 24 个 rule key 与分层、core 文本边界、工具说明的单一来源
与去重、占位符渲染，以及 resolve_rules 对历史配置的加固行为，防止后续编辑把方法论写回
core、把 schema 复制进工具说明，或让历史存储覆盖 core。
"""

from app.core.agent_actions import ACTIONS
from app.core.agent_rules import (
    CORE_KEYS,
    DEFAULT_RULES,
    RULE_BLOCKS,
    RULE_KEYS,
    TOOL_RULES,
    resolve_rules,
)
from app.core.frameworks import AD_HOC_FRAMEWORK, KNOWN_FRAMEWORKS

# rule key 是项目 overrides/disabled 的稳定引用：不得改名或删除（退役需保留别名至少一版）。
CORE_RULE_KEYS = frozenset({
    "entry.truth",
    "action.detail_first",
    "action.order",
    "ticket.protocol",
    "case.repo_required",
    "catalog.index_only",
    "platform.no_exec",
    "risk.document",
    "verification.card",
    "ingest.batch_budget",
    "evidence.exchange_first",
    "secrets.env_reference",
})
GUIDANCE_RULE_KEYS = frozenset({
    "whoami.brief",
    "operation.reuse_first",
    "requirement.coverage",
    "work.contract",
    "framework.naming",
    "ad_hoc.script",
    "tavern.marks",
    "case.fingerprint_reuse",
    "catalog.claim_first",
    "evidence.har_first",
    "har.valid",
    "har.nodeid",
})

# core 只写平台接入契约；这些测试方法论/框架技巧字样必须留在 guidance、action.detail 或 schema。
CORE_FORBIDDEN_PHRASES = (
    "你是执行工",
    "pytest 用",
    "--tb=line",
    "不写测试总结",
    "不要读 HAR",
    "人可手工执行",
    "≤60 字",
    "≤60字",
    "不要 mode=full",
    "不要输出覆盖率",
)

# 工具说明是摘要，逐条参数与 schema 指向 action.detail；超长说明通常意味着又内联了契约细节。
TOOL_TEXT_LIMIT = 260


def test_rule_keys_and_layers_are_stable() -> None:
    """24 个 rule key（12 core + 12 guidance）是对外兼容契约，键名与分层不可漂移。"""
    assert len(RULE_BLOCKS) == len(DEFAULT_RULES) == 24
    assert RULE_KEYS == CORE_RULE_KEYS | GUIDANCE_RULE_KEYS
    assert len(RULE_KEYS) == 24
    assert CORE_KEYS == CORE_RULE_KEYS
    assert len(CORE_KEYS) == 12
    assert RULE_KEYS - CORE_KEYS == GUIDANCE_RULE_KEYS
    assert len(GUIDANCE_RULE_KEYS) == 12

    layers = {block["key"]: block["layer"] for block in RULE_BLOCKS}
    assert {key for key, layer in layers.items() if layer == "core"} == CORE_RULE_KEYS
    assert {key for key, layer in layers.items() if layer == "guidance"} == GUIDANCE_RULE_KEYS


def test_core_rules_stay_contract_only() -> None:
    """core 文本只描述平台接入契约，不得夹带测试方法论或框架技巧字样。"""
    core_blocks = [block for block in RULE_BLOCKS if block["key"] in CORE_KEYS]
    assert len(core_blocks) == 12
    for block in core_blocks:
        text = block["text"]
        assert text.strip(), f"core 规则 {block['key']} 不能为空"
        assert "${" not in text, f"core 规则 {block['key']} 不应含未渲染占位符"
        for phrase in CORE_FORBIDDEN_PHRASES:
            assert phrase not in text, f"core 规则 {block['key']} 不应包含方法论字样 {phrase!r}"


def test_tools_are_single_source_and_point_to_action_detail() -> None:
    """工具说明是动作描述的唯一来源；参数细节指向 action.detail，不再复述旧字段与字数限制。"""
    assert set(TOOL_RULES) == {action["step"] for action in ACTIONS}
    assert all(action["description"] == TOOL_RULES[action["step"]] for action in ACTIONS)
    assert all(text.strip() for text in TOOL_RULES.values())

    upload = TOOL_RULES["upload_run"]
    assert "action.detail" in upload
    # 缺陷报告卡 schema 只在 action.detail 定义：旧字段名与字数限制不得回流到工具说明。
    assert "旧字段 hypothesis" not in upload
    assert "hypothesis" not in upload
    assert "≤60 字" not in upload
    assert "≤60字" not in upload
    assert "204" in TOOL_RULES["next_ticket"]

    overlong = {key: len(text) for key, text in TOOL_RULES.items() if len(text) > TOOL_TEXT_LIMIT}
    assert not overlong, f"工具说明过长，契约细节应交给 action.detail：{overlong}"


def test_verification_rule_points_to_schema() -> None:
    """缺陷报告卡规则留在 core，但字段 schema 只在 action.detail 一处维护，避免两处漂移。"""
    blocks = {block["key"]: block for block in RULE_BLOCKS}
    assert blocks["verification.card"]["layer"] == "core"
    assert "action.detail" in blocks["verification.card"]["text"]


def test_resolve_rules_cannot_override_core_from_stored_config() -> None:
    """历史存储残留的 core overrides/disabled 不可生效；未知或退役 key 静默忽略且不抛错。"""
    tampered = resolve_rules(
        {
            "mode": "append",
            "rules": [],
            "overrides": {key: "试图覆盖" for key in CORE_RULE_KEYS},
            "disabled": sorted(CORE_RULE_KEYS),
        }
    )
    assert tampered == DEFAULT_RULES
    assert all("试图覆盖" not in rule for rule in tampered)

    noisy = resolve_rules(
        {
            "mode": "append",
            "rules": [],
            "overrides": {"ghost.rule": "幽灵覆盖", "retired.rule": "已退役覆盖"},
            "disabled": ["ghost.rule", "retired.rule"],
        }
    )
    assert noisy == DEFAULT_RULES
    assert all("幽灵覆盖" not in rule and "已退役覆盖" not in rule for rule in noisy)


def test_guidance_can_be_disabled_and_overridden() -> None:
    """guidance 可按项目禁用或覆盖，任何裁剪下 core 都必须原样保留。"""
    defaults = {block["key"]: block["text"] for block in RULE_BLOCKS}
    custom_text = "Tavern YAML 的 marks 写项目约定的需求标记"
    resolved = resolve_rules(
        {
            "mode": "append",
            "rules": ["项目追加规则"],
            "overrides": {"tavern.marks": custom_text},
            "disabled": ["har.nodeid"],
        }
    )
    assert custom_text in resolved
    assert defaults["tavern.marks"] not in resolved
    assert defaults["har.nodeid"] not in resolved
    assert "项目追加规则" in resolved
    untouched_guidance = GUIDANCE_RULE_KEYS - {"tavern.marks", "har.nodeid"}
    for key in CORE_RULE_KEYS | untouched_guidance:
        assert defaults[key] in resolved

    core_only = resolve_rules({"disabled": sorted(GUIDANCE_RULE_KEYS)})
    expected_core = tuple(block["text"] for block in RULE_BLOCKS if block["key"] in CORE_KEYS)
    assert core_only == expected_core


def test_rule_placeholders_render_without_leaking_template_syntax() -> None:
    """规则占位符必须渲染成实际名称且不残留 ${；Tavern 单花括号变量语法原样保留。"""
    blocks = {block["key"]: block["text"] for block in RULE_BLOCKS}
    assert all("${" not in rule for rule in DEFAULT_RULES)
    assert "、".join(KNOWN_FRAMEWORKS) in blocks["framework.naming"]
    assert AD_HOC_FRAMEWORK in blocks["ad_hoc.script"]
    assert any("tavern.env_vars.KEY" in rule for rule in DEFAULT_RULES)
