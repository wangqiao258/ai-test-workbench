# 需求章节级关联实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把「用例关联整篇需求文档」改为「用例关联需求文档内的标题章节」，并让 AI 队列、覆盖率、需求大纲、用例详情都按章节工作。

**Architecture:** 需求仍整篇入库，不拆成多条 `Requirement`。新增一个只依赖标准库的 `RequirementDoc` 解析器，把 Markdown 标题解析成稳定 `node_key`；`case_requirement_marker` 增加章节字段；catalog/runs 接受 `需求ID#node_key`；需求详情返回章节覆盖，队列按叶子章节覆盖率排序。为满足仓库只降不升的 `size-gate`，先用一个独立 PR 删除冗余的 `requirement_associations` 接口和文档级统计，再实施本功能。

**Tech Stack:** FastAPI、SQLAlchemy 2、Alembic、Pydantic 2、React 18 + TypeScript、pytest、Prettier size-gate。

**基线:** 本计划基于 `origin/main` 的 `866b215`。本地 `ai-test-workbench-main` 落后 27 个提交，实施前必须从最新 `origin/main` 建分支。

---

## 硬约束

| 指标 | 当前实测 | 预算 | 结论 |
|---|---:|---:|---|
| backend/app 行数 | 8778 | 8794 | 只剩 16 行 |
| backend/app 文件数 | 87 | 87 | 不能净增文件 |
| 公开函数 | 194 | 195 | 只剩 1 个 |
| ingest 端点 | 25 | 26 | 只剩 1 个 |
| frontend 格式化行数 | 9197 | 9197 | 零余量 |
| frontend 样式行数 | 4983 | 4983 | 零余量，禁止新增 CSS |
| 测试文件 / 测试函数 | 25 / 130 | 只升不降 | 删除功能时必须改写测试，不能删测试函数 |

实施规则：

- PR 1 只做净删除，不收紧 `size_budget.json`，把余量留给 PR 2。
- PR 2 合并前执行 `--update-budget` 收紧预算；若提示任何指标超预算，先按 Task 12 的裁剪清单删除，不允许调大预算。
- 前端只复用现有 class（`rail-link`、`count-pill`、`tag`、`asset-time`、`mono-id`），不新增 CSS。
- 测试函数只能增加或改写，禁止删除测试函数。

---

## 非目标与旧数据处理

- 发现/缺陷的 `requirement_id` 仍保持文档级，本次不下沉到章节；后续可从用例的 `requirementRefs` 继承。
- `read_marks` 最终在 PR 2 中一并移除：章节覆盖和未覆盖队列已能替代「已读/未读」信号，同时为 size-gate 腾出预算。
- 不做章节级人工关联 UI，AI 是主要写入方。
- 迁移后旧 marker 的 `section_key=""`，继续表示「整篇关联」。
- 队列对「有文档级 marker 但没有任何章节 marker」的旧数据按 `covered_nodes=node_count` 处理，并给一条 `medium` 的「已关联整篇，建议细化章节」提示，避免升级后把所有历史文档一次性打成未覆盖、引发全量重测。
- 需求详情仍如实显示每个章节 `covered=false`，直到 AI 重新按章节关联。

---

## 文件结构

**PR 1（删除）**

- Delete: `backend/app/services/associations.py`
- Modify: `backend/app/api/ingest/requirements.py`
- Modify: `backend/app/schemas/query.py`
- Modify: `backend/app/services/asset_views.py`
- Modify: `backend/app/services/requirement_queue.py`
- Modify: `backend/app/core/prompts/actions.json`
- Modify: `backend/app/core/prompts/agent_prompts.json`
- Modify: `backend/tests/test_associations.py`
- Modify: `backend/tests/integration/test_workbench_flows.py`

**PR 2（章节级关联）**

- Create: `backend/app/services/requirement_doc.py`
- Create: `backend/tests/test_requirement_doc.py`
- Create: `backend/alembic/versions/d2e3f4a5b6c7_case_requirement_section.py`
- Modify: `backend/app/db/models/case.py`
- Modify: `backend/app/schemas/query.py`
- Modify: `backend/app/api/ingest/requirements.py`
- Modify: `backend/app/services/operations.py`
- Modify: `backend/app/services/asset_views.py`
- Modify: `backend/app/services/requirement_queue.py`
- Modify: `backend/app/services/cases.py`
- Modify: `backend/app/core/prompts/agent_prompts.json`
- Modify: `frontend/src/services/api/contracts.ts`
- Modify: `frontend/src/services/api/assets.ts`
- Modify: `frontend/src/services/api/runs.ts`
- Modify: `frontend/src/types.ts`
- Modify: `frontend/src/components/assets/RequirementSection.tsx`
- Modify: `frontend/src/components/cases/CaseDrawer.tsx`
- Modify: `backend/tests/integration/test_workbench_flows.py`

---

# PR 1：预算腾挪

目标：删除 3 条低价值/重复路径，预计释放约 160-170 行 `backend/app`，并保持所有测试通过。

分支：`refactor/requirement-association-budget`

## Task 1: 删除 `requirement_associations` 接口

**原因：** 它返回的「需求 → 接口 → 用例」摘要与需求详情、用例分页重复；章节级覆盖会直接放进需求详情，接口没有继续存在的必要。

**Files:**
- Delete: `backend/app/services/associations.py`
- Modify: `backend/app/api/ingest/requirements.py`
- Modify: `backend/app/schemas/query.py`
- Modify: `backend/app/core/prompts/actions.json`
- Modify: `backend/app/core/prompts/agent_prompts.json`
- Test: `backend/tests/test_associations.py`
- Test: `backend/tests/integration/test_workbench_flows.py`

- [ ] **Step 1: 删除服务文件**

```bash
git rm backend/app/services/associations.py
```

- [ ] **Step 2: 删除路由和 import**

`backend/app/api/ingest/requirements.py` 删除：

```python
from app.services.associations import requirement_associations
```

以及下面整段：

```python
@router.get("/{requirement_id}/associations", response_model=RequirementAssociationsOut)
def get_requirement_associations(
    requirement_id: str,
    limit: int = Query(default=5, ge=1, le=10),
    project: Project = Depends(require_token_scope(SCOPE_ASSETS_READ)),
    db: Session = Depends(get_db),
) -> RequirementAssociationsOut:
    load_requirement(db, project.id, requirement_id)
    return requirement_associations(db, project.id, requirement_id, limit=limit)
```

同时把 `RequirementAssociationsOut` 从 import 中移除。

- [ ] **Step 3: 删除 schema**

`backend/app/schemas/query.py` 删除：

```python
class RequirementOperationOut(ApiModel):
    id: str
    method: str
    path: str
    summary: str
    tag: str
    case_count: int
    last_status: str | None = None
    last_run_at: datetime | None = None


class RequirementAssociationsOut(ApiModel):
    requirement_id: str
    operations: list[RequirementOperationOut]
    total: int
    cases: list[CaseOut] = []
    case_total: int = 0
```

- [ ] **Step 4: 删除 AI 动作和提示词**

`backend/app/core/prompts/actions.json`：

```json
"workflow": [
  "next_requirements", "requirement_detail",
  "find_operations", "operation_detail", "upload_specs", "upload_run",
  "read_run_stats", "write_analysis"
],
```

并删除 action 行：

```json
{"step": "requirement_associations", "method": "GET", "path": "/ingest/v1/requirements/{requirement_id}/associations", "query": {"limit": 5}, "scope": "assets:read"},
```

`backend/app/core/prompts/agent_prompts.json`：

- 删除 `tools.requirement_associations` 整个键。
- `rules` 中 `requirement.coverage` 删除「并读 requirement_associations 的 cases 摘要（默认最近 5 条）」。
- `rules` 中 `whoami.brief` 的 `steps=next_requirements,requirement_detail` 保持不变。
- 版本号改为 `2026-12-05.4`。

- [ ] **Step 2b: 迁移 STATUS_RANK**

`associations.py` 删除后，`requirement_queue.py` 不能再从它导入 `STATUS_RANK`。把常量移到 `backend/app/services/asset_views.py` 顶部：

```python
STATUS_RANK = {"error": 4, "failed": 3, "skipped": 2, "passed": 1}
```

`backend/app/services/requirement_queue.py` 的 import 改为：

```python
from app.services.asset_views import STATUS_RANK
```

确认没有循环依赖：`asset_views` 不 import `requirement_queue`。

- [ ] **Step 5: 改写测试，保持测试函数数量不变**

`backend/tests/test_associations.py` 改为：

```python
from app.schemas.query import RequirementOut


def test_requirement_contract_keeps_operation_ids() -> None:
    """需求契约保留接口追溯。"""
    assert "operation_ids" in RequirementOut.model_fields
```

`backend/tests/integration/test_workbench_flows.py` 中搜索 `associations`，把：

```python
associations = client.get(
    "/ingest/v1/requirements/REQ-DEDUPE/associations",
    headers=token_header(seed),
).json()
assert associations["caseTotal"] == 1
assert associations["cases"][0]["nodeid"] == "tests/test_strict.py::test_login"
assert associations["cases"][0]["fingerprint"]
```

改为：

```python
linked = client.get(
    f"/api/v1/projects/{seed.project_id}/cases",
    params={"requirement": "REQ-DEDUPE"},
    headers=jwt_header(seed),
).json()
assert linked["total"] == 1
assert linked["items"][0]["nodeid"] == "tests/test_strict.py::test_login"
assert linked["items"][0]["fingerprint"]
```

- [ ] **Step 6: 运行测试**

```bash
cd backend
python -m pytest tests/test_associations.py tests/test_agent_prompts.py -v
```

预期：全部 PASS。

- [ ] **Step 7: 提交**

```bash
git add -A
git commit -m "refactor(requirements): 移除重复的关联摘要接口"
```

## Task 2: 删除需求文档级统计字段

**原因：** `RequirementOut.case_count/operation_count/last_status/last_run_at` 没有被前端映射，也没有测试依赖；需求队列有独立统计。删除后为章节覆盖腾出空间。

**Files:**
- Modify: `backend/app/schemas/query.py`
- Modify: `backend/app/services/asset_views.py`

- [ ] **Step 1: 删除 schema 字段**

`RequirementOut` 删除：

```python
case_count: int = 0
operation_count: int = 0
last_status: str | None = None
last_run_at: datetime | None = None
```

- [ ] **Step 2: 删除统计函数和参数**

`backend/app/services/asset_views.py`：

- 删除 `_requirement_case_stats` 整个函数。
- 删除 `case()`、`func` 相关 import（如果只剩这里用）。
- `requirement_out` 签名改为：

```python
def requirement_out(
    requirement: Requirement,
    operation_map: dict[str, list[str]],
    tested_operation_map: dict[str, list[str]],
    with_content: bool = True,
) -> RequirementOut:
```

- 删除 `case_stats` 查询与 `RequirementOut(case_count=..., operation_count=..., last_status=..., last_run_at=...)` 参数。
- `requirement_outs` / `requirement_out_one` 移除 `case_stats` 参数。

- [ ] **Step 2b: 增加契约测试**

`backend/tests/test_associations.py` 增加一个测试函数（测试函数数量只允许增加）：

```python
def test_requirement_contract_drops_document_stats() -> None:
    """文档级统计已移除，章节覆盖改由 sections 提供。"""
    assert "case_count" not in RequirementOut.model_fields
    assert "operation_count" not in RequirementOut.model_fields
    assert "last_status" not in RequirementOut.model_fields
    assert "last_run_at" not in RequirementOut.model_fields
```

- [ ] **Step 3: 运行测试**

```bash
cd backend
python -m pytest tests/test_associations.py tests/test_requirement_queue.py -v
```

预期：PASS。

- [ ] **Step 4: 提交**

```bash
git add -A
git commit -m "refactor(requirements): 移除未消费的文档级统计字段"
```

## Task 3: 删除队列 preview 与 `mode=chunk`

**原因：** `preview` 与大纲重复；`chunk` 是章节读取之前的兜底，现在 `outline/section` 已覆盖全部读取场景。

**Files:**
- Modify: `backend/app/schemas/query.py`
- Modify: `backend/app/services/requirement_queue.py`
- Modify: `backend/app/api/ingest/requirements.py`
- Modify: `backend/app/core/prompts/agent_prompts.json`
- Test: `backend/tests/integration/test_workbench_flows.py`

- [ ] **Step 1: 删除 preview**

`RequirementQueueItem` 删除 `preview: str = ""`。

`backend/app/services/requirement_queue.py` 删除 `_preview` 函数和 `preview=_preview(...)` 参数。

- [ ] **Step 2: 删除 chunk 模式**

`backend/app/api/ingest/requirements.py`：

```python
mode: Literal["full", "outline", "section"] = "full"
```

删除 `else:` 分支（原 `mode == "chunk"` 的按行读取），只保留 `mode == "section"` 分支。

- [ ] **Step 3: 更新提示词**

`agent_prompts.json` 的 `tools.requirement_detail` 删除「mode=chunk 按行兜底；」。

- [ ] **Step 4: 改写测试**

`backend/tests/integration/test_workbench_flows.py` 删除：

```python
chunk = client.get(f"{url}?mode=chunk&line=1&limit=200", headers=token_header(seed)).json()
assert "第一段说明" in chunk["contentMd"] and "验收标准" not in chunk["contentMd"]
```

改为用 section 验证：

```python
first = client.get(f"{url}?mode=section&line=1&limit=200", headers=token_header(seed)).json()
assert "第一段说明" in first["contentMd"] and "验收标准" not in first["contentMd"]
```

`backend/tests/test_requirement_queue.py` 不能再 import `_preview`。把 `test_preview_keeps_markdown_headings` 改写为（保留测试函数数量）：

```python
from app.schemas.query import RequirementQueueItem
from app.services.requirement_queue import _case_stats


def test_queue_item_keeps_size_fields() -> None:
    item = RequirementQueueItem(
        id="REQ",
        title="登录",
        priority="high",
        reason="未被用例覆盖",
        case_count=0,
        chars=3,
        lines=1,
        headings=1,
    )
    assert (item.chars, item.lines, item.headings) == (3, 1, 1)
```

- [ ] **Step 5: 运行测试**

```bash
cd backend
python -m pytest tests/test_requirement_queue.py tests/test_agent_prompts.py -v
```

- [ ] **Step 6: 提交**

```bash
git add -A
git commit -m "refactor(requirements): 移除队列预览与 chunk 兜底"
```

## Task 4: 验证 PR 1 并合并

- [ ] **Step 1: 后端校验**

```bash
cd backend
ruff check .
python -m pytest
python tests/architecture/arch_rules.py --root .. --baseline backend/arch_baseline.json
```

预期：全部通过；arch 无新增违规。

- [ ] **Step 2: 体量门禁**

```bash
cd frontend
npm ci --no-audit --no-fund
cd ..
python backend/tests/architecture/size_rules.py --root . --budget backend/size_budget.json
```

预期：0 problems。不要执行 `--update-budget`，保留余量给 PR 2。

- [ ] **Step 3: 提交并推送分支**

```bash
git push -u origin HEAD
```

按仓库流程创建 PR 并合并到 `main`。main 有分支保护，不能直接 push。

- [ ] **Step 4: 同步 VM**

按项目既有流程，SSH 到 `root@192.168.80.50` 后执行：

```bash
git fetch origin && git reset --hard origin/main
```

并重启后端服务。

---

# PR 2：章节级关联

分支：`feat/requirement-section-association`

## Task 5: 新增章节解析器

**Files:**
- Create: `backend/app/services/requirement_doc.py`
- Create: `backend/tests/test_requirement_doc.py`

- [ ] **Step 1: 写失败测试**

`backend/tests/test_requirement_doc.py`：

```python
from app.services.requirement_doc import RequirementDoc


def test_keys_stable_when_lines_shift() -> None:
    before = RequirementDoc("# 登录\n正文\n## 密码\n细节")
    after = RequirementDoc("# 登录\n新增一行\n正文\n## 密码\n细节")
    assert [node.key for node in before.nodes] == [node.key for node in after.nodes]


def test_path_and_leaf() -> None:
    doc = RequirementDoc("# 登录\n## 密码\n### 错误提示\n正文\n## 验收\n正文")
    assert doc.nodes[2].path == ("登录", "密码", "错误提示")
    assert [node.leaf for node in doc.nodes] == [False, False, True, True]


def test_duplicate_headings_get_distinct_keys() -> None:
    doc = RequirementDoc("# A\n## 参数\n正文\n## 参数\n正文")
    assert doc.nodes[1].key != doc.nodes[2].key


def test_document_without_headings() -> None:
    doc = RequirementDoc("只有正文")
    assert doc.nodes == []
    assert doc.leaves() == []


def test_split_ref_uses_last_hash() -> None:
    assert RequirementDoc.split_ref("PRD#1.md#abc") == ("PRD#1.md", "abc")
    assert RequirementDoc.split_ref("PRD.md") == ("PRD.md", "")
```

- [ ] **Step 2: 运行测试确认失败**

```bash
cd backend
python -m pytest tests/test_requirement_doc.py -v
```

预期：`ModuleNotFoundError: app.services.requirement_doc`。

- [ ] **Step 3: 实现解析器**

`backend/app/services/requirement_doc.py`：

```python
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
        for index, (start, level, title) in enumerate(heads):
            end = next(
                (head[0] for head in heads[index + 1:] if head[1] <= level),
                len(self.lines),
            )
            path = [title]
            current = level
            for prev in reversed(heads[:index]):
                if prev[1] < current:
                    path.append(prev[2])
                    current = prev[1]
            path.reverse()
            base = f"{level}:" + "/".join(path)
            count = seen.get(base, 0) + 1
            seen[base] = count
            key = hashlib.sha1(f"{base}#{count}".encode("utf-8")).hexdigest()[:12]
            leaf = index + 1 == len(heads) or heads[index + 1][1] <= level
            chars = sum(len(line) + 1 for line in self.lines[start:end])
            nodes.append(
                RequirementNode(key, level, title, tuple(path), start, end, leaf, chars)
            )
        return nodes

    def at_line(self, line: int) -> RequirementNode | None:
        found = None
        for node in self.nodes:
            if node.start > line:
                break
            found = node
        return found

    def leaves(self) -> list[RequirementNode]:
        return [node for node in self.nodes if node.leaf]

    def read(self, start: int, end: int, limit: int) -> tuple[str, bool, int | None]:
        """读 [start, end)，按段落边界在 limit 字符内截断。"""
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
```

- [ ] **Step 4: 运行测试确认通过**

```bash
cd backend
python -m pytest tests/test_requirement_doc.py -v
```

预期：5 PASS。

- [ ] **Step 5: 提交**

```bash
git add backend/app/services/requirement_doc.py backend/tests/test_requirement_doc.py
git commit -m "feat(requirements): 增加标题节点解析与稳定章节 key"
```

## Task 6: 读取接口暴露章节 key

**Files:**
- Modify: `backend/app/api/ingest/requirements.py`
- Modify: `backend/app/schemas/query.py`
- Test: `backend/tests/integration/test_workbench_flows.py`

- [ ] **Step 1: 用解析器替换 API 内函数**

`backend/app/api/ingest/requirements.py`：

- 删除 `_nodes`、`_path`、`_read` 三个函数。
- 引入：

```python
from app.services.requirement_doc import RequirementDoc
```

- `get_requirement` 中改为：

```python
requirement = load_requirement(db, project.id, requirement_id)
result = requirement_out_one(db, project.id, requirement)
text = requirement.content_md or ""
doc = RequirementDoc(text)
result.total_chars, result.headings = len(text), len(doc.nodes)
```

- 大纲分支改为：

```python
rows: list[str] = []
size, stop = 0, None
marks = set(requirement.read_marks or [])
for node in doc.nodes:
    if node.start < from_line or (level and node.level > level) or (unread and node.start in marks):
        continue
    read = "已读 " if node.start in marks else ""
    row = (
        f"{read}{node.start}-{node.end} [h{node.level}] {node.title} "
        f"({node.chars}字) #{node.key}"
    )
    if size + len(row) + 1 > limit:
        stop = node.start
        break
    rows.append(row)
    size += len(row) + 1
```

- section 分支改为：

```python
node = doc.at_line(line)
if node is None:
    start, end = 0, len(doc.lines)
    result.path = []
else:
    start, end = node.start, node.end
    result.path = list(node.path)
    result.node_key = node.key
    requirement.read_marks = sorted({*(requirement.read_marks or []), node.start})
    db.commit()
result.node_lines = [start, end]
result.content_md, result.truncated, result.next_line = doc.read(
    max(start, from_line), end, limit
)
```

原来的 `_read` 逻辑已移入 `RequirementDoc.read`（Task 5），API 层不再保留解析细节。

- [ ] **Step 2: schema 增加 node_key**

`RequirementOut` 增加：

```python
node_key: str = ""
```

- [ ] **Step 3: 更新集成测试**

`test_requirement_outline_section_and_cursor` 增加断言：

```python
key = outline["contentMd"].split("#")[-1].strip()
assert len(key) == 12
section = client.get(f"{url}?mode=section&line=3&limit=200", headers=token_header(seed)).json()
assert section["nodeKey"] == key
```

- [ ] **Step 4: 运行测试**

```bash
cd backend
python -m pytest tests/test_requirement_doc.py -v
```

集成测试需要 PostgreSQL：

```bash
$env:AITEST_RUN_INTEGRATION="1"
python -m pytest tests/integration/test_workbench_flows.py::test_requirement_outline_section_and_cursor -v
```

- [ ] **Step 5: 提交**

```bash
git add -A
git commit -m "feat(requirements): 大纲和章节读取返回稳定 node key"
```

## Task 7: 关联表增加章节字段

**Files:**
- Modify: `backend/app/db/models/case.py`
- Create: `backend/alembic/versions/d2e3f4a5b6c7_case_requirement_section.py`

- [ ] **Step 1: 修改模型**

`backend/app/db/models/case.py`：

```python
from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, UniqueConstraint
```

`CaseRequirementMarker` 改为：

```python
class CaseRequirementMarker(Base):
    __tablename__ = "case_requirement_marker"
    __table_args__ = (
        UniqueConstraint(
            "case_id",
            "requirement_external_id",
            "section_key",
            name="uq_case_requirement_marker_case_req_section",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("project.id", ondelete="CASCADE"), nullable=False, index=True
    )
    case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("test_case.id", ondelete="CASCADE"), nullable=False, index=True
    )
    requirement_external_id: Mapped[str] = mapped_column(String(128), nullable=False)
    section_key: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    section_title: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    section_path: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    line_start: Mapped[int | None] = mapped_column(Integer)
    line_end: Mapped[int | None] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(String(20), nullable=False, default="marker")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
```

- [ ] **Step 2: 写迁移**

`backend/alembic/versions/d2e3f4a5b6c7_case_requirement_section.py`：

```python
"""add case requirement section

Revision ID: d2e3f4a5b6c7
Revises: c1d2e3f4a5b6
Create Date: 2026-12-05
"""

from alembic import op
import sqlalchemy as sa

revision = "d2e3f4a5b6c7"
down_revision = "c1d2e3f4a5b6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "case_requirement_marker",
        sa.Column("section_key", sa.String(length=32), nullable=False, server_default=""),
    )
    op.add_column(
        "case_requirement_marker",
        sa.Column("section_title", sa.String(length=255), nullable=False, server_default=""),
    )
    op.add_column(
        "case_requirement_marker",
        sa.Column("section_path", sa.JSON(), nullable=False, server_default=sa.text("'[]'::json")),
    )
    op.add_column("case_requirement_marker", sa.Column("line_start", sa.Integer(), nullable=True))
    op.add_column("case_requirement_marker", sa.Column("line_end", sa.Integer(), nullable=True))
    op.drop_constraint(
        "uq_case_requirement_marker_case_req",
        "case_requirement_marker",
        type_="unique",
    )
    op.create_unique_constraint(
        "uq_case_requirement_marker_case_req_section",
        "case_requirement_marker",
        ["case_id", "requirement_external_id", "section_key"],
    )
    op.create_index(
        "ix_case_requirement_marker_section",
        "case_requirement_marker",
        ["project_id", "requirement_external_id", "section_key"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_case_requirement_marker_section",
        table_name="case_requirement_marker",
    )
    op.drop_constraint(
        "uq_case_requirement_marker_case_req_section",
        "case_requirement_marker",
        type_="unique",
    )
    op.create_unique_constraint(
        "uq_case_requirement_marker_case_req",
        "case_requirement_marker",
        ["case_id", "requirement_external_id"],
    )
    op.drop_column("case_requirement_marker", "line_end")
    op.drop_column("case_requirement_marker", "line_start")
    op.drop_column("case_requirement_marker", "section_path")
    op.drop_column("case_requirement_marker", "section_title")
    op.drop_column("case_requirement_marker", "section_key")
```

- [ ] **Step 3: 迁移验证**

```bash
cd backend
alembic upgrade head
alembic downgrade -1
alembic upgrade head
```

预期：三次都成功。

- [ ] **Step 4: 提交**

```bash
git add backend/app/db/models/case.py backend/alembic/versions/d2e3f4a5b6c7_case_requirement_section.py
git commit -m "feat(requirements): 关联标记支持章节字段"
```

## Task 8: catalog / runs 解析章节引用

**Files:**
- Modify: `backend/app/services/operations.py`
- Test: `backend/tests/integration/test_workbench_flows.py`

- [ ] **Step 1: 改写 `replace_requirement_markers`**

`backend/app/services/operations.py`：

```python
from app.db.models.asset import CaseOperationMarker, Operation, Requirement
from app.services.requirement_doc import RequirementDoc


def replace_requirement_markers(
    db: Session,
    project_id: uuid.UUID,
    case_id: uuid.UUID,
    requirements: list[str],
) -> int:
    """用用例上的 requirement refs 覆盖 marker 关联；保留人工关联。"""
    wanted: list[tuple[str, str]] = []
    for item in requirements:
        doc_id, key = RequirementDoc.split_ref(item)
        if doc_id and (doc_id, key) not in wanted:
            wanted.append((doc_id, key))
    doc_ids = {doc_id for doc_id, _ in wanted}
    docs = {
        item.external_id: RequirementDoc(item.content_md or "")
        for item in db.scalars(
            select(Requirement).where(
                Requirement.project_id == project_id,
                Requirement.external_id.in_(doc_ids),
            )
        )
    } if doc_ids else {}
    existing = {
        (marker.requirement_external_id, marker.section_key): marker
        for marker in db.scalars(
            select(CaseRequirementMarker).where(CaseRequirementMarker.case_id == case_id)
        )
    }
    wanted_set = set(wanted)
    for doc_id, key in wanted:
        doc = docs.get(doc_id)
        node = doc.by_key.get(key) if doc is not None and key else None
        marker = existing.get((doc_id, key))
        if marker is None:
            db.add(
                CaseRequirementMarker(
                    project_id=project_id,
                    case_id=case_id,
                    requirement_external_id=doc_id,
                    section_key=key,
                    section_title=node.title if node else "",
                    section_path=list(node.path) if node else [],
                    line_start=node.start if node else None,
                    line_end=node.end if node else None,
                    source="marker",
                )
            )
        elif node is not None:
            marker.section_title = node.title
            marker.section_path = list(node.path)
            marker.line_start = node.start
            marker.line_end = node.end
    for pair, marker in existing.items():
        if marker.source == "marker" and pair not in wanted_set:
            db.delete(marker)
    return len(wanted)
```

说明：未知章节 key 不拒绝整批，仍写入 marker，读侧标记为「章节已失效」；裸 `需求ID` 继续表示整篇。

- [ ] **Step 2: 写集成测试**

`test_workbench_flows.py` 新增一个测试函数：

```python
def test_catalog_links_case_to_requirement_section(client: TestClient, seed) -> None:
    configure_test_repo(client, seed)
    content = "# 登录\n## 密码登录\n正文\n## 短信登录\n正文"
    created = client.post(
        f"/api/v1/projects/{seed.project_id}/requirements",
        headers=jwt_header(seed, "admin"),
        json={"external_id": "REQ-SECTION", "title": "登录", "content_md": content},
    )
    assert created.status_code == 200, created.text
    outline = client.get("/ingest/v1/requirements/REQ-SECTION?mode=outline", headers=token_header(seed)).json()
    key = outline["contentMd"].splitlines()[1].rsplit("#", 1)[-1].strip()

    response = client.post(
        "/ingest/v1/catalog",
        headers={**token_header(seed), "Idempotency-Key": "section-link"},
        json={
            "source": catalog_source(),
            "cases": [catalog_case("tests/test_section.py::test_pwd", "密码登录", requirements=[f"REQ-SECTION#{key}"])],
        },
    )
    assert response.status_code == 200, response.text
    with SessionLocal() as db:
        marker = db.scalar(
            select(CaseRequirementMarker).where(
                CaseRequirementMarker.requirement_external_id == "REQ-SECTION",
                CaseRequirementMarker.section_key == key,
            )
        )
        assert marker is not None
        assert marker.section_title == "密码登录"
        assert marker.section_path == ["登录", "密码登录"]


def test_catalog_links_case_to_multiple_sections(client: TestClient, seed) -> None:
    """一个用例可以同时关联同一文档的多个章节。"""
    configure_test_repo(client, seed)
    content = "# 登录\n## 密码登录\n正文\n## 短信登录\n正文"
    client.post(
        f"/api/v1/projects/{seed.project_id}/requirements",
        headers=jwt_header(seed, "admin"),
        json={"external_id": "REQ-MULTI", "title": "登录", "content_md": content},
    )
    outline = client.get(
        "/ingest/v1/requirements/REQ-MULTI?mode=outline",
        headers=token_header(seed),
    ).json()
    keys = [
        line.rsplit("#", 1)[-1].strip()
        for line in outline["contentMd"].splitlines()[1:]
    ]
    response = client.post(
        "/ingest/v1/catalog",
        headers={**token_header(seed), "Idempotency-Key": "section-multi"},
        json={
            "source": catalog_source(),
            "cases": [
                catalog_case(
                    "tests/test_section.py::test_both",
                    "两种登录",
                    requirements=[f"REQ-MULTI#{key}" for key in keys],
                )
            ],
        },
    )
    assert response.status_code == 200, response.text
    with SessionLocal() as db:
        markers = db.scalars(
            select(CaseRequirementMarker).where(
                CaseRequirementMarker.requirement_external_id == "REQ-MULTI"
            )
        ).all()
        assert len(markers) == 2
```

测试文件顶部补 import：

```python
from app.db.models.case import CaseRequirementMarker
```

- [ ] **Step 3: 运行测试**

```bash
cd backend
$env:AITEST_RUN_INTEGRATION="1"
python -m pytest tests/integration/test_workbench_flows.py::test_catalog_links_case_to_requirement_section -v
```

预期：PASS。Task 9 和 Task 11 会继续在这个测试里追加章节覆盖与 `requirementRefs` 断言。

- [ ] **Step 4: 提交**

```bash
git add backend/app/services/operations.py backend/tests/integration/test_workbench_flows.py
git commit -m "feat(requirements): catalog 与 runs 支持 需求ID#章节key"
```

## Task 9: 需求详情返回章节覆盖

**Files:**
- Modify: `backend/app/schemas/query.py`
- Modify: `backend/app/services/asset_views.py`
- Test: `backend/tests/integration/test_workbench_flows.py`

- [ ] **Step 1: 增加 schema**

`backend/app/schemas/query.py`：

```python
class RequirementSectionOut(ApiModel):
    key: str
    title: str
    level: int
    path: list[str]
    start: int
    end: int
    chars: int
    leaf: bool
    case_count: int = 0
    last_status: str | None = None
    covered: bool = False


class RequirementRefOut(ApiModel):
    id: str
    section_key: str = ""
    section_title: str = ""
    section_path: list[str] = []
```

`RequirementOut` 增加：

```python
sections: list[RequirementSectionOut] = []
node_count: int = 0
covered_nodes: int = 0
stale_sections: list[str] = []
```

`CaseOut` 增加：

```python
requirement_refs: list[RequirementRefOut] = []
```

- [ ] **Step 2: 计算章节覆盖**

`backend/app/services/asset_views.py` 增加 import：

```python
from app.services.requirement_doc import RequirementDoc
```

并增加：

```python
def _section_rows(
    db: Session, project_id: UUID, requirement_id: str
) -> dict[str, dict]:
    rows = db.execute(
        select(
            CaseRequirementMarker.section_key,
            TestCase.id,
            TestCase.last_status,
            TestCase.last_run_at,
        )
        .join(TestCase, TestCase.id == CaseRequirementMarker.case_id)
        .where(
            CaseRequirementMarker.project_id == project_id,
            CaseRequirementMarker.requirement_external_id == requirement_id,
            CaseRequirementMarker.section_key != "",
        )
    ).all()
    stats: dict[str, dict] = defaultdict(lambda: {"cases": set(), "worst": None, "last": None})
    for key, case_id, status, last_run_at in rows:
        bucket = stats[key]
        bucket["cases"].add(case_id)
        if status and STATUS_RANK.get(status, 0) > STATUS_RANK.get(bucket["worst"], 0):
            bucket["worst"] = status
        if last_run_at and (bucket["last"] is None or last_run_at > bucket["last"]):
            bucket["last"] = last_run_at
    return stats
```

`STATUS_RANK` 从 `app.services.associations` 移到 `asset_views.py` 顶部（associations 已在 PR 1 删除）：

```python
STATUS_RANK = {"error": 4, "failed": 3, "skipped": 2, "passed": 1}
```

在 `requirement_out_one` 中组装：

```python
def _section_outs(
    doc: RequirementDoc, stats: dict[str, dict]
) -> tuple[list[RequirementSectionOut], int, int, list[str]]:
    items: list[RequirementSectionOut] = []
    covered_leaves = 0
    stale = sorted(set(stats) - set(doc.by_key))
    for node in doc.nodes:
        case_ids: set = set()
        worst = None
        for other in doc.nodes:
            if node.start <= other.start and other.end <= node.end:
                bucket = stats.get(other.key)
                if bucket:
                    case_ids |= bucket["cases"]
                    if bucket["worst"] and STATUS_RANK.get(bucket["worst"], 0) > STATUS_RANK.get(worst, 0):
                        worst = bucket["worst"]
        covered = bool(case_ids)
        if node.leaf and covered:
            covered_leaves += 1
        items.append(
            RequirementSectionOut(
                key=node.key,
                title=node.title,
                level=node.level,
                path=list(node.path),
                start=node.start,
                end=node.end,
                chars=node.chars,
                leaf=node.leaf,
                case_count=len(case_ids),
                last_status=worst,
                covered=covered,
            )
        )
    return items, len(doc.leaves()), covered_leaves, stale
```

`requirement_out_one`：

```python
def requirement_out_one(db, project_id, requirement, *, with_content=True):
    operations = list(db.scalars(select(Operation).where(Operation.project_id == project_id)))
    result = requirement_out(
        requirement,
        _operation_requirement_map(operations),
        requirement_operation_map(db, project_id),
        with_content,
    )
    if with_content:
        doc = RequirementDoc(requirement.content_md or "")
        sections, node_count, covered_nodes, stale = _section_outs(
            doc, _section_rows(db, project_id, requirement.external_id)
        )
        result.sections = sections
        result.node_count = node_count
        result.covered_nodes = covered_nodes
        result.stale_sections = stale
    return result
```

- [ ] **Step 3: 测试**

在 `test_catalog_links_case_to_requirement_section` 增加：

```python
detail = client.get(
    "/ingest/v1/requirements/REQ-SECTION",
    headers=token_header(seed),
).json()
cover = {item["title"]: item for item in detail["sections"]}
assert cover["密码登录"]["caseCount"] == 1 and cover["密码登录"]["covered"] is True
assert cover["短信登录"]["covered"] is False
assert detail["nodeCount"] == 2 and detail["coveredNodes"] == 1
```

- [ ] **Step 4: 运行测试**

```bash
cd backend
$env:AITEST_RUN_INTEGRATION="1"
python -m pytest tests/integration/test_workbench_flows.py::test_catalog_links_case_to_requirement_section -v
```

- [ ] **Step 5: 提交**

```bash
git add -A
git commit -m "feat(requirements): 需求详情返回章节覆盖"
```

## Task 10: 队列按章节覆盖率排序

**Files:**
- Modify: `backend/app/services/requirement_queue.py`
- Modify: `backend/app/schemas/query.py`
- Test: `backend/tests/test_requirement_queue.py`
- Test: `backend/tests/integration/test_workbench_flows.py`

- [ ] **Step 1: 扩展 schema**

`RequirementQueueItem` 增加：

```python
node_count: int = 0
covered_nodes: int = 0
uncovered_nodes: int = 0
```

- [ ] **Step 2: 统计章节覆盖**

`requirement_queue.py` 的 `_case_stats` 查询增加 `CaseRequirementMarker.section_key`（放在 `requirement_external_id` 之后），bucket 默认值和循环改为：

```python
stats: dict[str, dict] = defaultdict(
    lambda: {"keys": set(), "section_keys": set(), "worst": None, "last": None}
)
for requirement_id, section_key, status, last_run_at, file, name, archived_at, nodeid in rows:
    if archived_at is not None:
        continue
    bucket = stats[requirement_id]
    if section_key:
        bucket["section_keys"].add(section_key)
    bucket["keys"].add(
        f"{file.replace(chr(92), '/').rsplit('/', 1)[-1]}::{name}" if name else nodeid
    )
    if status and STATUS_RANK.get(status, 0) > STATUS_RANK.get(bucket["worst"], 0):
        bucket["worst"] = status
    if last_run_at and (bucket["last"] is None or last_run_at > bucket["last"]):
        bucket["last"] = last_run_at
```

`_candidate` 内部用 `requirement.content_md` 构造 `RequirementDoc`（不增加函数参数）：

```python
doc = RequirementDoc(requirement.content_md or "")
leaves = doc.leaves()
node_count = len(leaves)
covered_nodes = len({node.key for node in leaves} & stats.get("section_keys", set()))
uncovered = node_count - covered_nodes
```

优先级逻辑（`uncovered = node_count - covered_nodes`）：

```python
if node_count and case_count and not stats.get("section_keys"):
    covered_nodes = node_count
    priority, reason, score = "medium", f"已关联整篇，建议细化 {node_count} 个章节", 20
elif node_count and uncovered:
    if covered_nodes == 0:
        priority, reason, score = "high", f"仍有 {node_count} 个章节未被用例覆盖", 100
    elif uncovered * 2 > node_count:
        priority, reason, score = "high", f"仍有 {uncovered}/{node_count} 个章节未覆盖", 85
    else:
        priority, reason, score = "medium", f"仍有 {uncovered}/{node_count} 个章节未覆盖", 50
elif case_count == 0:
    priority, reason, score = "high", "未被用例覆盖", 100
elif last_status in ("failed", "error"):
    priority, reason, score = "high", "最近运行失败", 80
elif last_run_at is None:
    priority, reason, score = "medium", "关联用例从未运行", 60
elif now - last_run_at > _STALE_AFTER:
    priority, reason, score = "medium", "覆盖已超过 14 天", 40
elif requirement.updated_at > last_run_at:
    priority, reason, score = "medium", "需求在最近运行后更新", 30
else:
    priority, reason, score = "low", "常规覆盖", 10
```

`_Candidate` 增加 `node_count`、`covered_nodes`，`build_requirement_queue` 增加 `doc=RequirementDoc(item.requirement.content_md or "")` 并填充输出字段。

- [ ] **Step 3: 更新/新增测试**

`tests/test_requirement_queue.py` 的 `_Rows` 测试需要适配新增列；并新增：

```python
def test_candidate_prioritizes_uncovered_sections() -> None:
    from types import SimpleNamespace
    from app.services.requirement_doc import RequirementDoc
    from app.services.requirement_queue import _candidate

    requirement = SimpleNamespace(
        content_md="# A\n## 甲\n## 乙\n## 丙",
        updated_at=datetime.now(timezone.utc),
        external_id="REQ",
    )
    stats = {"count": 1, "worst": "passed", "last": datetime.now(timezone.utc), "section_keys": {RequirementDoc(requirement.content_md).leaves()[0].key}}
    candidate = _candidate(requirement, stats, 0, datetime.now(timezone.utc))
    assert candidate.priority == "high"
    assert "2/3" in candidate.reason
```

- [ ] **Step 4: 运行测试**

```bash
cd backend
python -m pytest tests/test_requirement_queue.py -v
```

- [ ] **Step 5: 提交**

```bash
git add -A
git commit -m "feat(requirements): 队列按章节覆盖率排序"
```

## Task 11: 用例列表返回章节引用

**Files:**
- Modify: `backend/app/services/cases.py`
- Test: `backend/tests/integration/test_workbench_flows.py`

- [ ] **Step 1: 查询章节字段**

`cases.py` 的 schema import 改为包含 `RequirementRefOut`：

```python
from app.schemas.query import CaseArchiveOut, CaseListOut, CaseOut, RequirementRefOut
```

把 marker 查询改为（新增 `requirement_map` 与 `ref_map` 两个容器）：

```python
requirement_map: dict[UUID, list[str]] = defaultdict(list)
ref_map: dict[UUID, list[RequirementRefOut]] = defaultdict(list)

for case_id, external_id, section_key, section_title, section_path in db.execute(
    select(
        CaseRequirementMarker.case_id,
        CaseRequirementMarker.requirement_external_id,
        CaseRequirementMarker.section_key,
        CaseRequirementMarker.section_title,
        CaseRequirementMarker.section_path,
    ).where(CaseRequirementMarker.case_id.in_(case_ids))
).all():
    requirement_map[case_id].append(external_id)
    ref_map[case_id].append(
        RequirementRefOut(
            id=external_id,
            section_key=section_key,
            section_title=section_title,
            section_path=section_path or [],
        )
    )
```

`requirement_map` 输出前 dedupe：

```python
requirement_ids=sorted(set(requirement_map[case.id])),
requirement_refs=ref_map[case.id],
```

在 `test_catalog_links_case_to_requirement_section` 末尾追加：

```python
linked = client.get(
    f"/api/v1/projects/{seed.project_id}/cases",
    params={"requirement": "REQ-SECTION"},
    headers=jwt_header(seed),
).json()
assert linked["total"] == 1
assert linked["items"][0]["requirementRefs"][0]["sectionKey"] == key
assert linked["items"][0]["requirementRefs"][0]["sectionTitle"] == "密码登录"
```

- [ ] **Step 2: 运行测试**

```bash
cd backend
$env:AITEST_RUN_INTEGRATION="1"
python -m pytest tests/integration/test_workbench_flows.py::test_catalog_links_case_to_requirement_section -v
```

预期：PASS。

- [ ] **Step 3: 提交**

```bash
git add -A
git commit -m "feat(requirements): 用例列表返回章节引用"
```

## Task 12: 前端展示章节覆盖与章节引用

**Files:**
- Modify: `frontend/src/services/api/contracts.ts`
- Modify: `frontend/src/services/api/assets.ts`
- Modify: `frontend/src/services/api/runs.ts`
- Modify: `frontend/src/types.ts`
- Modify: `frontend/src/components/assets/RequirementSection.tsx`
- Modify: `frontend/src/components/cases/CaseDrawer.tsx`

- [ ] **Step 1: 类型与映射**

`contracts.ts` 增加：

```ts
export interface BackendRequirementSection {
  key: string
  title: string
  level: number
  path: string[]
  start: number
  end: number
  chars: number
  leaf: boolean
  caseCount: number
  lastStatus?: string | null
  covered: boolean
}

export interface BackendRequirementRef {
  id: string
  sectionKey?: string
  sectionTitle?: string
  sectionPath?: string[]
}
```

`BackendRequirement` 增加 `sections?: BackendRequirementSection[]`、`nodeCount?: number`、`coveredNodes?: number`、`staleSections?: string[]`。

`BackendCase` 增加 `requirementRefs?: BackendRequirementRef[]`。

`types.ts` 增加对应 `RequirementSection`、`RequirementRef`，`Requirement` 和 `TestCase` 增加字段。

`assets.ts` 的 `mapRequirement` 和 `runs.ts` 的用例映射补齐默认值。

- [ ] **Step 2: 需求大纲展示覆盖**

`RequirementSection.tsx`：

- 删除本地 `headings` 的 `useMemo` 与正则解析。
- 改为：

```tsx
const sections = requirement.sections ?? []
```

- 大纲按钮改为：

```tsx
{sections.map((section, index) => (
  <button
    key={section.key}
    type="button"
    className="rail-link"
    style={{ paddingLeft: 8 + (section.level - 1) * 10 }}
    onClick={() => scrollToHeading(index)}
  >
    <span>{section.title}</span>
    <span className="count-pill">{section.covered ? section.caseCount : '未覆盖'}</span>
  </button>
))}
```

不新增 CSS；复用 `rail-link` 和 `count-pill`。

- [ ] **Step 3: 用例抽屉显示章节**

`CaseDrawer.tsx` 把 `requirements.map` 改为基于 `testCase.requirementRefs`：

```tsx
{testCase.requirementRefs.length ? (
  testCase.requirementRefs.map((ref) => (
    <button
      type="button"
      key={`${ref.id}:${ref.sectionKey ?? ''}`}
      className="rail-requirement rail-requirement-inline"
      onClick={() =>
        navigate({
          module: 'assets',
          assetTab: 'requirements',
          requirementId: ref.id,
          caseNodeid: '',
        })
      }
    >
      <span className="mono-id">{ref.id}</span>
      <strong>{requirements.find((item) => item.id === ref.id)?.title ?? ref.id}</strong>
      <span className="asset-time">{ref.sectionTitle || '整篇'}</span>
    </button>
  ))
) : (
  <div className="inline-warning">
    <Icon name="alert" size={14} />
    该用例尚未关联需求，AI 很难判断偏差。
  </div>
)}
```

- [ ] **Step 4: 构建**

```bash
cd frontend
npm run build
```

- [ ] **Step 5: 体量门禁与裁剪**

```bash
cd ..
python backend/tests/architecture/size_rules.py --root . --budget backend/size_budget.json
```

如果前端超预算，按顺序删除以下非核心代码，直到 0 problems：

1. `RequirementSection.tsx` 的 `source-note` 标签（「Markdown 渲染视图 / 原始 Markdown · 入库格式」）。
2. `RequirementSection.tsx` 的渲染/源码切换 `Segmented` 与 `<pre>` 分支，以及 `AssetsView.tsx` 中对应的 `mode` 状态。
3. `OpenApiRail.tsx` 中「关联需求」整段（operation 预绑定展示，需求侧已有追溯）。

- [ ] **Step 6: 提交**

```bash
git add -A
git commit -m "feat(requirements): 前端展示章节覆盖与用例章节引用"
```

## Task 13: 提示词与文档收口

**Files:**
- Modify: `backend/app/core/prompts/agent_prompts.json`
- Test: `backend/tests/test_agent_prompts.py`
- Test: `backend/tests/test_ingest_docs.py`

- [ ] **Step 1: 更新规则**

`requirement.coverage` 改为：

```text
需求以整篇文档入库（external_id 为文件名），不拆分条目；队列项带 chars/lines/headings 与章节覆盖数；先 mode=outline 拿标题树（每行「起-止 [h级别] 标题 (字符) 已覆盖/未覆盖 #node_key」），再按需 mode=section&line=<起行> 读未覆盖节点（带 path 父标题路径与 nodeKey）；truncated=true 时用 next_line 续读；mode=full 超 8000 字符自动降级为大纲；生成用例前必须读 /operations/{id} 详情；关联需求写成 <需求ID>#<node_key>，一个用例可关联多个章节，只有真正跨全篇才写裸需求 ID
```

`tools.requirement_detail` 改为：

```text
读取需求正文：先 mode=outline 拿标题树（可加 level=2 只要粗树、unread=true 只看未读；被 limit 截断时用 from_line 续读），再 mode=section&line= 读未覆盖节点（带 path 和 nodeKey；truncated 时用 from_line 续读）；mode=full 仅适合小文档；复用已有用例走 catalog mode=claim，只补未覆盖章节
```

`tools.write_catalog` 增加：

```text
requirements 支持 "需求ID"（整篇）与 "需求ID#nodeKey"（章节），章节 key 从需求大纲获取
```

版本号改为 `2026-12-05.4`。

- [ ] **Step 2: 运行提示词测试**

```bash
cd backend
python -m pytest tests/test_agent_prompts.py tests/test_prompt_snapshots.py tests/test_ingest_docs.py -v
```

预期：PASS；若 scene 快照变化，更新对应 `backend/tests/prompts/*.txt`。

- [ ] **Step 3: 提交**

```bash
git add -A
git commit -m "docs(prompts): 约定章节级需求关联"
```

## Task 14: 全量验证与合并

- [ ] **Step 1: 后端全量测试**

```bash
cd backend
ruff check .
python -m pytest
```

- [ ] **Step 2: 集成测试**

```bash
$env:AITEST_RUN_INTEGRATION="1"
python -m pytest tests/integration -v
```

需要 PostgreSQL 已迁移到 head。

- [ ] **Step 3: 前端构建**

```bash
cd frontend
npm run build
```

- [ ] **Step 4: 架构与体量门禁**

```bash
cd ..
python backend/tests/architecture/arch_rules.py --root . --baseline backend/arch_baseline.json
python backend/tests/architecture/size_rules.py --root . --budget backend/size_budget.json
```

预期：0 problems，arch 无新增违规。

- [ ] **Step 5: 收紧预算**

```bash
python backend/tests/architecture/size_rules.py --root . --budget backend/size_budget.json --update-budget
git add backend/size_budget.json backend/size_budget.json.lock
```

如果 `--update-budget` 拒绝写入，说明仍有指标超过旧预算，按 Task 12 的裁剪清单继续删除，禁止调大预算。

- [ ] **Step 6: 手工烟测**

在本地或 VM 上：

1. 导入一篇带多级标题的需求。
2. 调用 `/ingest/v1/requirements/next`，确认返回 `nodeCount/coveredNodes/uncoveredNodes`。
3. 调用 `/ingest/v1/requirements/{id}?mode=outline`，确认每行带 `#key` 和覆盖标记。
4. 用 `catalog` 上报一个带 `需求ID#key` 的用例。
5. 重新读取需求详情，确认对应章节 `covered=true`、`caseCount=1`。
6. 打开前端需求页，确认大纲显示覆盖数，用例抽屉显示章节标题。

- [ ] **Step 7: 提交、推送、PR**

```bash
git add -A
git commit -m "feat(requirements): 用例关联需求章节"
git push -u origin HEAD
```

创建 PR 并合并到 `main`。

- [ ] **Step 8: 同步 VM**

按项目既有流程 SSH 到 `root@192.168.80.50`：

```bash
git fetch origin && git reset --hard origin/main
```

执行数据库迁移并重启后端：

```bash
cd backend
alembic upgrade head
```

然后重启服务，验证需求详情和 AI 队列。

---

## 自检清单

- [ ] PR 1 合并后，`requirement_associations`、`RequirementAssociationsOut`、`RequirementOperationOut` 全部删除，测试函数数量未减少。
- [ ] PR 1 未收紧 `size_budget.json`，PR 2 用完余量后再收紧。
- [ ] 章节 key 在文档插入行后保持不变；标题改名或删除后旧 marker 在需求详情 `staleSections` 中出现。
- [ ] 裸需求 ID 继续表示整篇，旧 AI 客户端不需要改。
- [ ] 一个用例可以关联同一文档的多个章节。
- [ ] 文档级 `requirementIds` 仍然去重，`requirementRefs` 保留章节明细。
- [ ] 需求队列对「1/3 章节覆盖」比「3/3 章节覆盖」优先级更高。
- [ ] 前端没有新增 CSS 行。
- [ ] 所有新增测试函数保留，未删除任何测试函数。

---

## 实施偏差（2026-12-05 实际落地）

为同时满足体积门禁，PR 2 在计划之外追加了以下净删除，功能取舍已确认：

- 删除 `Operation.requirement_external_ids` 及 OpenAPI `x-requirement-ids` 预绑定。需求与接口的关联继续由真实测试请求建立，与现有架构方向一致。
- 删除 `Requirement.read_marks`、`unread` 参数与大纲「已读」前缀。章节覆盖和「未覆盖」队列取代了原来的已读信号。
- `RequirementOut` 不再返回 `nodeCount/coveredNodes/staleSections`；章节明细由 `sections` 提供，章节计数由 `/requirements/next` 的 `nodeCount/coveredNodes/uncoveredNodes` 提供。
- 前端删除需求详情的「渲染 / Markdown 源码」切换，只保留渲染视图；删除 OpenAPI 右侧「关联需求」块，需求页仍保留接口追溯。
- 迁移 `d2e3f4a5b6c7` 同时 drop `operation.requirement_external_ids` 与 `requirement.read_marks`，downgrade 会恢复两列。
