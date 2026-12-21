from pathlib import Path

import pytest

from app.core.agent_rules import DEFAULT_RULES, TOOL_RULES, render_prompt

SNAPSHOTS = Path(__file__).parent / "prompts"

CASES: dict[str, dict[str, object]] = {
    "token_onboarding": {
        "secret": "atw_snapshot",
        "origin": "http://example.test",
        "scopes": "runs:read",
    },
    "token_onboarding_assets": {
        "secret": "atw_snapshot",
        "origin": "http://example.test",
        "scopes": "assets:read",
    },
    "finding_ticket": {
        "ref": "FND-001",
        "origin": "http://example.test",
        "url": "/ingest/v1/findings/FND-001?ticket=abc123",
        "minutes": 60,
        "expires": "2026-12-02T13:00:00+00:00",
    },
    "defect_ticket": {
        "ref": "DEF-1001",
        "origin": "http://example.test",
        "url": "/ingest/v1/defects/DEF-1001?ticket=abc123",
        "minutes": 60,
        "expires": "2026-12-02T13:00:00+00:00",
    },
    "ingest_docs": {},
}


@pytest.mark.parametrize("scene", CASES)
def test_scene_prompt_matches_snapshot(scene: str) -> None:
    """提示词变更必须先更新 tests/prompts/*.txt，让改动在 review 中可见。"""
    expected = (SNAPSHOTS / f"{scene}.txt").read_text(encoding="utf-8").rstrip("\n")
    rendered = render_prompt(scene, **CASES[scene])
    assert "${" not in rendered
    assert rendered == expected


def test_default_rules_match_snapshot() -> None:
    expected = (SNAPSHOTS / "rules.txt").read_text(encoding="utf-8").rstrip("\n")
    assert "\n".join(DEFAULT_RULES) == expected


def test_tool_rules_match_snapshot() -> None:
    expected = (SNAPSHOTS / "tools.txt").read_text(encoding="utf-8").rstrip("\n")
    rendered = "\n".join(f"{step}: {TOOL_RULES[step]}" for step in sorted(TOOL_RULES))
    assert rendered == expected
