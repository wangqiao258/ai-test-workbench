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
            end = next(
                (head[0] for head in heads[index + 1:] if head[1] <= level),
                len(self.lines),
            )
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
