import copy

import pytest

from app.api.v1.agent_rules import _validate
from app.core import agent_rules
from app.core.errors import ApiError


def _valid() -> dict:
    return copy.deepcopy(agent_rules._PROMPTS)


def test_validate_accepts_default_prompts() -> None:
    _validate(_valid())


def test_validate_rejects_missing_tool_rule() -> None:
    data = _valid()
    data["tools"].pop("upload_run")
    with pytest.raises(ApiError) as exc:
        _validate(data)
    assert exc.value.code == "invalid_prompts"


def test_validate_rejects_missing_ticket_placeholder() -> None:
    data = _valid()
    data["scenes"]["finding_ticket"] = "请分析 ${ref}：${origin}${url}"
    with pytest.raises(ApiError) as exc:
        _validate(data)
    assert "finding_ticket" in exc.value.message


def test_validate_rejects_duplicate_rule_key() -> None:
    data = _valid()
    data["rules"].append(copy.deepcopy(data["rules"][0]))
    with pytest.raises(ApiError) as exc:
        _validate(data)
    assert exc.value.code == "invalid_prompts"
