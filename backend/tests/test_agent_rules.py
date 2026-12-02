import pytest
from pydantic import ValidationError

from app.schemas.project import AgentRulesIn


def test_agent_rules_trim_and_drop_empty() -> None:
    payload = AgentRulesIn(rules=["  first  ", "", "   ", "second"])
    assert payload.rules == ["first", "second"]


def test_agent_rules_reject_too_long_rule() -> None:
    with pytest.raises(ValidationError):
        AgentRulesIn(rules=["x" * 501])


def test_agent_rules_normalize_overrides_and_disabled() -> None:
    payload = AgentRulesIn(
        mode="append",
        overrides={" tavern.marks ": " 项目 marks "},
        disabled=["har.nodeid", "har.nodeid", " "],
    )
    assert payload.overrides == {"tavern.marks": "项目 marks"}
    assert payload.disabled == ["har.nodeid"]
