"""需求 Markdown 的标题节点解析与稳定 key。"""

import hashlib
import re
from dataclasses import dataclass

_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*$")


@dataclass(frozen=True)
class RequirementNode:
    key: str
    level: int
    title: str
    path: tuple[str, ...]
    start: int
    end: int
    leaf: bool
    chars: int


class RequirementDoc:
    """把整篇需求解析成标题节点；key 只由标题路径和同级序号决定。"""

    def __init__(self, content: str) -> None:
        self.lines = content.splitlines()
        self.nodes = self._parse()
        self.by_key = {node.key: node for node in self.nodes}

    def _parse(self) -> list[RequirementNode]:
        heads: list[tuple[int, int, str]] = []
        for index, line in enumerate(self.lines):
            match = _HEADING.match(line.lstrip())
            if match:
                heads.append((index, len(match.group(1)), match.group(2)))
        nodes: list[RequirementNode] = []
        seen: dict[str, int] = {}
        stack: list[tuple[int, str]] = []
        for index, (start, level, title) in enumerate(heads):
            while stack and stack[-1][0] >= level:
                stack.pop()
            path = tuple([item[1] for item in stack] + [title])
            stack.append((level, title))
            end = next((head[0] for head in heads[index + 1:] if head[1] <= level), len(self.lines))
            base = f"{level}:" + "/".join(path)
            count = seen.get(base, 0) + 1
            seen[base] = count
            key = hashlib.sha1(f"{base}#{count}".encode()).hexdigest()[:12]
            leaf = index + 1 == len(heads) or heads[index + 1][1] <= level
            chars = sum(len(line) + 1 for line in self.lines[start:end])
            nodes.append(
                RequirementNode(key, level, title, path, start, end, leaf, chars)
            )
        return nodes

    def at_line(self, line: int) -> RequirementNode | None:
        hits = [node for node in self.nodes if node.start <= line]
        return hits[-1] if hits else None

    def leaves(self) -> list[RequirementNode]:
        return [node for node in self.nodes if node.leaf]

    def section_hash(self, node: RequirementNode) -> str:
        return hashlib.sha256("\n".join(self.lines[node.start:node.end]).encode()).hexdigest()[:16]

    def section_text(self, node: RequirementNode) -> str:
        return "\n".join(self.lines[node.start:node.end])

    def read(self, start: int, end: int, limit: int) -> tuple[str, bool, int | None]:
        taken: list[str] = []
        size, stop = 0, end
        for index in range(start, end):
            if size + len(self.lines[index]) + 1 > limit:
                stop = index
                break
            taken.append(self.lines[index])
            size += len(self.lines[index]) + 1
        while stop < end and len(taken) > 1 and taken[-1].strip():
            taken.pop()
            stop -= 1
        return "\n".join(taken), stop < end, (stop if stop < end else None)

    @staticmethod
    def split_ref(value: str) -> tuple[str, str]:
        """'doc#key' -> ('doc', 'key')；没有 # 时 key 为空，表示整篇。"""
        doc, sep, key = value.strip().rpartition("#")
        return (doc, key) if sep else (value.strip(), "")


_METHOD_RULES = (
    ("permission", ("权限", "角色", "租户", "越权", "隔离", "登录", "授权", "admin")),
    ("boundary", ("分页", "数量", "长度", "为空", "最大", "最小", "上限", "重复", "并发")),
    ("negative", ("非法", "无效", "不存在", "校验", "必填", "异常", "失败", "错误")),
    ("idempotency", ("幂等", "重复提交", "重试")),
    ("consistency", ("一致", "同步", "状态", "落库", "更新", "删除")),
    ("ui", ("页面", "菜单", "展示", "交互", "跳转", "可见", "渲染", "按钮", "弹窗",
            "点击", "筛选", "收起", "展开")),
)
# 这些框架跑出来的用例本质上就是 UI 验证，不该靠中文用例名去碰运气猜手段。
_UI_FRAMEWORKS = ("playwright", "cypress", "miniprogram-automator")
# 标签必须整词命中：直接子串匹配 "ui" 会误伤 build/guide/quick 之类的英文词。
_UI_TAGS = frozenset({"ui", "e2e", "interaction", "visual", "dom"})
_WRITE_WORDS = ("新增", "创建", "修改", "更新", "删除", "提交", "导入", "审批", "绑定", "解绑", "上传")
# 每个手段的合法变体：slug 进库做去重键，label 是给 AI 看的中文说明。
# 一个格子的容量就是它的变体数——不设数字上限，而是"同变体不可重复声明"，
# 这样 +1/+2/+3 式变种刷单在结构上无法登记，真正不同的变体仍可各占一条。
METHOD_VARIANTS: dict[str, dict[str, str]] = {
    "contract": {"success": "成功路径", "error_code": "响应结构/错误码",
                 "schema": "字段类型与必填"},
    "data": {"persist": "落库/状态变化", "query": "查询结果符合场景 then",
             "rollback": "失败时数据不变"},
    "permission": {"low_role": "低权限账号", "cross_tenant": "跨租户 token",
                   "unauthenticated": "未登录/凭证失效"},
    "boundary": {"empty": "空结果/最小值", "limit": "上限/分页", "overflow": "越界拒绝"},
    "negative": {"invalid_input": "非法输入", "missing_ref": "不存在/重复"},
    "idempotency": {"repeat": "重复提交", "replay": "重放无副作用"},
    "consistency": {"multi_step": "多步骤后状态一致", "cross_service": "跨服务数据一致"},
    "ui": {"visible": "页面可见性", "interaction": "交互流程"},
}

_BIZ_WORDS = ("支持", "仅", "只能", "必须", "不得", "不允许", "不能", "需要", "应当", "当", "如果", "则",
              "返回", "展示", "隐藏", "校验", "限制", "上限", "最多", "分页", "每页", "默认",
              "同步", "更新", "删除", "绑定", "解绑")
_CANDIDATE_SPLIT = re.compile(r"[\n。；;]+")
_TITLE_SPLIT = re.compile(r"[，,：:]")
# 需求里大量是排版标题而非业务规则；把它们编译成场景会淹没真实缺口，
# 让工单永远做不完、也让"某格缺 UI 验证"这类信号找不到。
_NOISE_TITLES = frozenset({
    "功能概述", "功能说明", "基本信息展示", "业务规则说明", "截图示例",
    "页面说明", "字段说明", "交互说明", "备注", "说明",
})


@dataclass(frozen=True)
class ScenarioDraft:
    key: str
    title: str
    given: str
    when: str
    then: str
    business_rule: str
    methods: tuple[dict, ...]


class ScenarioCompiler:
    """把需求章节编译成业务场景，并推导验证手段。规则优先，结果稳定可缓存。"""

    @classmethod
    def compile(
        cls, section_key: str, section_title: str, text: str, kind: str = "business"
    ) -> list[ScenarioDraft]:
        candidates = cls._candidates(text)
        if not candidates:
            candidates = [section_title or text[:80]]
        drafts: list[ScenarioDraft] = []
        seen: set[str] = set()
        for line in candidates[:8]:
            title = cls._title(line)
            norm = cls._normalize(title)
            if not norm or norm in seen:
                continue
            seen.add(norm)
            key = hashlib.sha1(f"{section_key}:{norm}".encode()).hexdigest()[:12]
            drafts.append(ScenarioDraft(
                key=key,
                title=title,
                given=section_title,
                when=line,
                then=cls._then(line),
                business_rule=line,
                methods=tuple(cls._methods(f"{section_title} {line}", kind)),
            ))
        return drafts

    @classmethod
    def method_for_case(cls, name: str, tags: list[str], framework: str = "") -> str:
        if (framework or "").strip().lower() in _UI_FRAMEWORKS:
            return "ui"
        if _UI_TAGS & {(tag or "").strip().lower() for tag in tags}:
            return "ui"
        blob = f"{name or ''} {' '.join(tags or [])}".lower()
        for method, words in _METHOD_RULES:
            if any(word in blob for word in words):
                return method
        return "data" if any(word in blob for word in _WRITE_WORDS) else "contract"

    @classmethod
    def best_index(cls, name: str, tags: list[str], drafts: list[ScenarioDraft]) -> int:
        if len(drafts) <= 1:
            return 0
        text = f"{name or ''} {' '.join(tags or [])}"
        grams = cls._grams(text)
        scores = [len(grams & cls._grams(f"{item.title}{item.business_rule}")) for item in drafts]
        best = max(scores)
        return scores.index(best) if best else 0

    @classmethod
    def _candidates(cls, text: str) -> list[str]:
        text = re.sub(r"```.*?```", "", text, flags=re.S)
        items: list[str] = []
        for raw in _CANDIDATE_SPLIT.split(text):
            line = raw.strip(" \t-*|0123456789.、)）")
            if not (6 <= len(line) <= 200):
                continue
            if cls._title(line).strip("*# ") in _NOISE_TITLES:
                continue
            if any(word in line for word in _BIZ_WORDS):
                items.append(line)
        return items

    @staticmethod
    def _title(line: str) -> str:
        head = _TITLE_SPLIT.split(line, 1)[0].strip()
        return (head or line.strip())[:40]

    @staticmethod
    def _then(line: str) -> str:
        for marker in ("则", "返回", "展示", "不得", "不允许", "应当"):
            index = line.find(marker)
            if index > 0:
                return line[index:]
        return line

    @staticmethod
    def _normalize(value: str) -> str:
        return re.sub(r"[\W_]+", "", value or "").lower()

    @staticmethod
    def _grams(value: str) -> set[str]:
        text = re.sub(r"[\W_]+", "", value or "")
        return {text[index:index + 2] for index in range(len(text) - 1)}

    @classmethod
    def _methods(cls, blob: str, kind: str) -> list[dict]:
        specs = {
            "contract": {"required": True, "minCases": 1},
            "data": {"required": True, "minCases": 1},
        }
        for method, words in _METHOD_RULES:
            if any(word in blob for word in words):
                specs[method] = {
                    "required": True,
                    "minCases": 2 if method in ("permission", "boundary") else 1,
                }
        if any(word in blob for word in _WRITE_WORDS):
            specs.setdefault("idempotency", {"required": True, "minCases": 1})
            specs.setdefault("consistency", {"required": True, "minCases": 1})
        if kind == "risk":
            specs["permission"] = {"required": True, "minCases": 2}
            specs.setdefault("negative", {"required": True, "minCases": 1})
        return [
            {
                "method": method,
                **spec,
                "maxCases": len(METHOD_VARIANTS[method]),
                "variants": [
                    {"key": slug, "label": label}
                    for slug, label in METHOD_VARIANTS[method].items()
                ],
            }
            for method, spec in specs.items()
        ]

