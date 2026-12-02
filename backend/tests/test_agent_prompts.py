from app.core.agent_actions import ACTIONS
from app.core.agent_rules import (
    DEFAULT_RULES,
    PROMPT_VERSION,
    TOOL_RULES,
    normalize_origin,
    render_prompt,
    scope_advice,
)


def test_every_action_has_tool_rule() -> None:
    """动作协议与提示词必须一一对应，避免新增动作时忘记写说明。"""
    assert {action["step"] for action in ACTIONS} == set(TOOL_RULES)
    assert all(action["description"] for action in ACTIONS)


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


def test_token_prompt_includes_credentials_and_scope_advice() -> None:
    prompt = render_prompt(
        "token_onboarding",
        secret="atw_secret",
        origin="http://example.test",
        scopes="assets:read",
        scope_advice=scope_advice(["assets:read"]),
    )
    assert "X-Project-Token: atw_secret" in prompt
    assert "http://example.test/ingest/v1/whoami" in prompt
    assert "资产令牌" in prompt


def test_scope_advice_falls_back_for_mixed_scopes() -> None:
    assert "只执行" in scope_advice(["assets:read", "runs:read"])


def test_origin_normalization() -> None:
    assert (
        normalize_origin("http://127.0.0.1:5173/", "http://fallback")
        == "http://127.0.0.1:5173"
    )
    assert normalize_origin("javascript:alert(1)", "http://fallback/") == "http://fallback"
    assert normalize_origin(None, "http://fallback/") == "http://fallback"
