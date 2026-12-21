import pytest

from app.api.v1.agent_rules import _diff
from app.core.agent_actions import ACTIONS
from app.core.agent_rules import (
    CORE_KEYS,
    DEFAULT_RULES,
    MANIFEST_VERSION,
    PROMPT_VERSION,
    RULE_BLOCKS,
    RULE_KEYS,
    TOOL_RULES,
    normalize_origin,
    render_prompt,
    resolve_rules,
    validate_rule_text,
)

# rule key 是项目 overrides/disabled 的兼容契约：不得改名或删除，退役需保留别名至少一版。
EXPECTED_CORE_KEYS = frozenset({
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
EXPECTED_GUIDANCE_KEYS = frozenset({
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
CORE_FORBIDDEN_PHRASES = (
    "你是执行工",
    "pytest 用",
    "--tb=line",
    "不写测试总结",
    "不要读 HAR",
    "人可手工执行",
    "≤60 字",
    "不要 mode=full",
    "不要输出覆盖率",
)


def test_every_action_has_tool_rule() -> None:
    """动作协议与提示词必须一一对应，避免新增动作时忘记写说明。"""
    assert {action["step"] for action in ACTIONS} == set(TOOL_RULES)
    assert all(action["description"] for action in ACTIONS)


def test_rule_blocks_have_keys_and_layers() -> None:
    assert all(block["key"] and block["layer"] in {"core", "guidance"} for block in RULE_BLOCKS)
    assert 0 < len(CORE_KEYS) < len(RULE_BLOCKS)


def test_default_rules_render_placeholders() -> None:
    assert not any("${" in rule for rule in DEFAULT_RULES)
    assert any("tavern.env_vars.KEY" in rule for rule in DEFAULT_RULES)


def test_ticket_prompt_stays_on_ticket_endpoint() -> None:
    prompt = render_prompt(
        "finding_ticket",
        ref="FND-1",
        origin="http://example.test",
        url="/ingest/v1/findings/FND-1?ticket=abc",
        minutes=60,
        expires="2026-12-02T13:00:00+00:00",
    )
    assert "FND-1" in prompt
    assert "curl -s 'http://example.test/ingest/v1/findings/FND-1?ticket=abc'" in prompt
    assert "/whoami" not in prompt
    assert "60 分钟" in prompt
    assert PROMPT_VERSION


def test_token_prompts_include_scope_specific_advice() -> None:
    common = {"secret": "atw_secret", "origin": "http://example.test", "scopes": "assets:read"}
    assets = render_prompt("token_onboarding_assets", **common)
    generic = render_prompt("token_onboarding", **{**common, "scopes": "runs:read"})
    assert "X-Project-Token: atw_secret" in assets
    assert "http://example.test/ingest/v1/whoami" in assets
    assert "资产令牌" in assets
    assert "资产令牌" not in generic


def test_resolve_rules_keeps_core_and_applies_layers() -> None:
    guidance = [block for block in RULE_BLOCKS if block["layer"] == "guidance"]
    disabled_key = guidance[0]["key"]
    override_key = guidance[1]["key"]
    resolved = resolve_rules(
        {
            "mode": "append",
            "rules": ["项目追加规则"],
            "overrides": {override_key: "覆盖后的规则"},
            "disabled": [disabled_key],
        }
    )
    assert "项目追加规则" in resolved
    assert "覆盖后的规则" in resolved
    assert guidance[0]["text"] not in resolved
    assert all(block["text"] in resolved for block in RULE_BLOCKS if block["key"] in CORE_KEYS)


def test_resolve_rules_keeps_core_for_legacy_custom_list() -> None:
    legacy = resolve_rules(["旧版整段替换规则"])
    assert "旧版整段替换规则" in legacy
    assert all(block["text"] in legacy for block in RULE_BLOCKS if block["key"] in CORE_KEYS)


def test_rules_diff_reports_added_and_removed() -> None:
    assert _diff(("a", "b"), ("b", "c")) == {"added": ["c"], "removed": ["a"]}


def test_origin_normalization() -> None:
    assert (
        normalize_origin("http://127.0.0.1:5173/", "http://fallback")
        == "http://127.0.0.1:5173"
    )
    assert normalize_origin("javascript:alert(1)", "http://fallback/") == "http://fallback"
    assert normalize_origin(None, "http://fallback/") == "http://fallback"


def test_rule_keys_are_stable_contract() -> None:
    """rule key 是项目 overrides/disabled 的兼容契约，不得改名或删除。"""
    assert RULE_KEYS == EXPECTED_CORE_KEYS | EXPECTED_GUIDANCE_KEYS
    assert len(RULE_KEYS) == 24


def test_layers_split_core_and_guidance() -> None:
    assert CORE_KEYS == EXPECTED_CORE_KEYS
    assert len(CORE_KEYS) == 12
    guidance_keys = {block["key"] for block in RULE_BLOCKS if block["layer"] == "guidance"}
    assert guidance_keys == EXPECTED_GUIDANCE_KEYS


def test_core_rules_stay_platform_contract() -> None:
    """core 只写平台接入契约，不夹带测试方法论或框架技巧。"""
    core_text = "\n".join(block["text"] for block in RULE_BLOCKS if block["layer"] == "core")
    for phrase in CORE_FORBIDDEN_PHRASES:
        assert phrase not in core_text


def test_verification_card_and_upload_run_point_to_action_detail() -> None:
    card = next(block for block in RULE_BLOCKS if block["key"] == "verification.card")
    assert "action.detail" in card["text"]
    assert "action.detail" in TOOL_RULES["upload_run"]


def test_validate_rule_text_allows_only_known_placeholders() -> None:
    validate_rule_text("框架 ${frameworks}，临时脚本 ${ad_hoc}，Tavern 用 {tavern.env_vars.KEY}")
    validate_rule_text("价格 $$ 是字面量")
    for bad in ("未知 ${unknown}", "非法 ${}", "字面量 $5"):
        with pytest.raises(ValueError):
            validate_rule_text(bad)


def test_manifest_version_matches_prompt_version() -> None:
    assert MANIFEST_VERSION == PROMPT_VERSION == "2026-12-21.1"


def test_resolve_rules_never_applies_core_overrides_from_legacy_storage() -> None:
    core_blocks = [block for block in RULE_BLOCKS if block["key"] in CORE_KEYS]
    resolved = resolve_rules(
        {
            "mode": "append",
            "rules": [],
            "overrides": {block["key"]: "篡改后的平台约束" for block in core_blocks},
            "disabled": [block["key"] for block in core_blocks],
        }
    )
    assert "篡改后的平台约束" not in resolved
    assert resolved == DEFAULT_RULES


def test_resolve_rules_ignores_unknown_or_retired_keys() -> None:
    resolved = resolve_rules(
        {
            "mode": "append",
            "rules": ["项目追加规则"],
            "overrides": {"retired.rule": "已退役规则", "unknown.rule": "未知规则"},
            "disabled": ["retired.rule", "unknown.rule"],
        }
    )
    assert "已退役规则" not in resolved
    assert "未知规则" not in resolved
    assert resolved == DEFAULT_RULES + ("项目追加规则",)
