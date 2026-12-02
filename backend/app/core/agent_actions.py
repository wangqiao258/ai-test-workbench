"""AI 接入动作清单：唯一来源，whoami 与 action 详情共用。

路径、方法与权限属于协议；description 属于提示词，统一放在 agent_rules 的数据文件里。
"""

import json
from pathlib import Path

from app.core.agent_rules import TOOL_RULES

SCOPE_ANY = "any"

_DATA = json.loads((Path(__file__).parent / "prompts" / "actions.json").read_text(encoding="utf-8"))
WORKFLOW_STEPS = tuple(_DATA["workflow"])

ACTIONS = tuple({**a, "description": TOOL_RULES[a["step"]]} for a in _DATA["actions"])
