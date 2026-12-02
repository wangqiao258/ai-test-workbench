from app.api.v1.agent_rules import _diff
from app.core.agent_actions import ACTIONS
from app.core.agent_rules import (
    CORE_KEYS,
    DEFAULT_RULES,
    PROMPT_VERSION,
    RULE_BLOCKS,
    TOOL_RULES,
    normalize_origin,
    render_prompt,
    resolve_rules,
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
