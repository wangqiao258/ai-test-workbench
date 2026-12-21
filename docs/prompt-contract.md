# 平台提示词契约（prompt-contract）

> 目标：平台提示词只回答「怎么接、交什么、平台怎么判、违反返回什么码」。**不教 AI 怎么做测试。**

## 为什么平台提示词不能教测试

旧版平台提示词把三类内容混在一起：平台协议（whoami、quota、rework）、测试方法论（框架参数、HAR/日志阅读策略、报告写作教学）、角色训话（"你是执行工"）。实测的问题：

1. **会过期且无法校验。** 方法论没有对应的后端校验：框架换了、后端策略改了，提示词里的"最佳实践"就成了错误指导，测试却依然全绿。
2. **覆盖不了项目差异。** 平台层写得越具体，越不适用于所有项目；项目层要么复述平台文本，要么和平台打架。
3. **不可审计。** 一条规则说不清违反它会发生什么（422、409，还是 rework），评审只能凭感觉，规则只增不减。
4. **制造第二份事实源。** 字段长度、必填、旧字段 422 的真相在 `schemas/ingest.py`；提示词里再写一份，漂移后 AI 信的是提示词、撞的是 422。

结论：平台全局只保留**平台接入契约**；怎么做测试交给 Agent 会话/系统提示，项目事实交给**项目补充规则**。

## 准入标准：一条平台规则凭什么留下

每条平台规则必须至少命中一项，否则删除或下沉：

1. 能指向一处**后端校验**（文件 + 字段/分支），违反会 4xx；
2. 能指向一个**错误码或 rework 原因码**（如 `locked_rule`、`ticket_new_limit`、`quota_not_met`）；
3. 能指向一次**历史事故**（不写就会真实踩坑，有记录或测试可查）。

只命中"这样做更好"的是方法论：放 `guidance`，或移到 Agent 会话/系统提示。

## 五份信息的职责分工

| 载体 | 回答什么 | 写什么 | 不写什么 |
|---|---|---|---|
| 平台全局提示词（`agent_prompts.json`） | 怎么接、交什么格式、平台怎么判、违反返回什么码 | whoami 入口、action.detail 先读、quota 含义、失败要带缺陷报告卡、错误码与 rework 码 | 框架参数、阅读策略、怎么设计用例 |
| 项目补充规则（`project.agent_rules`） | 本项目事实与偏好 | 入口、环境、账号/数据准备、框架、命名、业务优先级 | 复述平台协议（单次 50 条、422 约束等） |
| 需求文档 | 什么算对 | 业务规则、验收预期、场景（given/when/then） | 怎么测、用什么框架 |
| SUT OpenAPI / API 文档 | 被测契约 | 路径、请求体、状态码、业务码 | 平台接入协议 |
| Agent 会话/系统提示 | 怎么测、读什么、上下文预算 | 测试策略、框架参数、HAR/日志阅读策略、角色设定、报告写作 | 平台硬契约（一律以 whoami 下发的为准） |

## 三层规则（key 是兼容契约）

| 层 | 放什么 | 项目能否改 | 下发方式 |
|---|---|---|---|
| `core`（锁定） | 硬契约：流程顺序、硬性格式、能触发 4xx/rework 的约束 | 不能覆盖、不能禁用 | 始终下发，历史配置里的覆盖也会被忽略 |
| `guidance`（默认开启） | 可调的操作约定与提示性偏好 | 可 `overrides` / `disabled` | 默认下发；被禁用则不下发 |
| 项目层（`append` / `overrides` / `replace`） | 只写本项目事实与偏好 | 项目管理员维护 | 追加在平台规则之后；`replace` 也只替换 `guidance` |

**core 判定标准**：在准入标准 1/2/3 之上再问一句「违反它，平台会不会拒绝或判 rework？」答案是否 → 不是 core。core 集合每次变动都会影响项目原来能否禁用某条规则，升级时必须逐条评估并在版本说明里写清。

## 单一事实源

| 约束 | 唯一来源 | 其它地方只做 |
|---|---|---|
| 字段长度/必填/枚举/旧字段 422 | `schemas/ingest.py` 的 `Field(description=...)` 与校验器 | `/ingest/openapi.json`、`action.detail` 自动反映 |
| rework 原因码 | `services/requirement_queue.py` 的 `accept_ticket_run` | `upload_run` 的 `action.detail` 与 `reworkReasons` 错误体给码表和含义 |
| 动作 path/method/scope/workflow | `core/prompts/actions.json` | `tools` 的 key 必须与 actions 的 `step` 一一对应 |
| 规则与工具摘要 | `core/prompts/agent_prompts.json` 的 `rules` / `tools` | 不复述字段细节，只写「读 `action.detail?view=compact`」这类指路 |
| 场景模板 | `agent_prompts.json` 的 `scenes` | 必需占位符以 `api/v1/agent_rules.py` 的 `_PROMPT_REQUIRED` 为准 |
| 工单一次新增上限 | `services/requirement_queue.py` 的 `MAX_NEW_PER_TICKET`（当前 3）；超限 409 `ticket_new_limit` | `next_ticket` / `write_catalog` 说明只写数字与错误码 |

## 修改流程（按顺序）

1. **先改真相**：schema/校验或错误体。需要新错误码或新 rework 原因时，先改代码并补测试。
2. **再改提示词**：`backend/app/core/prompts/agent_prompts.json`。新增规则默认先放 `guidance`；rules/tools 只写摘要与指路。
3. **升版本**：同步升 `agent_prompts.json` 的 `version` 与 `backend/app/core/agent_rules.py` 的 `MANIFEST_VERSION`（`PROMPT_VERSION` 由 `version` 派生，whoami 与访问日志都带它）。
4. **同步快照**：`backend/tests/prompts/rules.txt`、`tools.txt`；场景模板变化时同步对应 `*.txt`。快照必须与提示词改动在同一提交里，让 diff 可审。
5. **跑门禁**：`ruff check backend`、`cd backend && pytest`、size-gate、arch-gate（即 AGENTS.md 的四条命令）。
6. **页面发布**：`PUT /api/v1/prompts` 保存或激活都会走 `_validate`：`version` 非空；tools 覆盖全部动作；规则 `key` 唯一、`layer ∈ {core, guidance}`、至少一条 `core`；规则正文只允许 `${frameworks}`、`${ad_hoc}` 两个占位符且能渲染（`validate_rule_text`，字面量 `$` 写成 `$$`）；场景必需占位符齐全。任一项不满足返回 400 `invalid_prompts`，不落版本、不切换 active。

## 兼容性红线

- **24 个 rule key 不得改名、不得删除。** 项目的 `overrides` / `disabled` 存的是 key，改名会让历史配置静默失效或直接 400。退役需保留别名/兼容解析至少一版，确认无项目引用后再删。
- **未知或已退役的 key 在历史配置中静默忽略，不得抛错。** `resolve_rules` 读历史 `overrides` / `disabled` 时只对当前存在的 key 生效；只有新提交的 `PUT` 带未知 key 才返回 400 `unknown_rule_key`。
- **`resolve_rules` 不允许历史 overrides/disabled 覆盖或屏蔽 core。** 旧版 `list` 与 `mode=replace` 也只替换 `guidance`，core 永远保留。
- **覆盖或禁用 core 返回 400 `locked_rule`。** core 集合变动会影响项目能否禁用规则，必须同步评估前端展示、文档与版本说明。
- **新增规则默认进 `guidance`**；升为 core 是破坏性变更（原来可关的规则变成不可关）。
- **规则失效必须被测试发现**：`tests/test_prompt_contract.py` 锁 key 集合、core 集合、快照文件与占位符。

## 禁止事项

- 不要把框架参数、HAR/日志阅读策略、角色训话（"你是执行工"）、报告写作教学写进 core。放 `guidance`，或放 Agent 会话/系统提示。
- 不要在 rules/tools 里复述 schema 字段细节（长度、必填、枚举、旧字段名）——那是第二份事实源。
- 不要把项目事实（入口地址、账号、环境）写进平台全局提示词；项目规则也不要复述平台协议。
- 不要手改 `backend/tests/prompts/*.txt` 让测试变绿；快照变化必须对应 `agent_prompts.json` 的真实改动。
- 不要改名或删除 rule key。
- 不要手改 `backend/size_budget.json`、`backend/arch_baseline.json` 等门禁基线（见 AGENTS.md）。

## 相关文件

| 文件 | 作用 |
|---|---|
| `backend/app/core/prompts/agent_prompts.json` | 平台提示词单一事实源：`version` / `rules` / `tools` / `scenes` |
| `backend/app/core/prompts/actions.json` | 动作协议：`workflow` 与各动作的 path/method/scope |
| `backend/app/core/agent_actions.py` | 把 actions 与 tools 拼成 `ACTIONS`，供 whoami 与 action.detail 共用 |
| `backend/app/core/agent_rules.py` | 加载、分层、`resolve_rules`；`CORE_KEYS`、`RULE_KEYS`、`PROMPT_VERSION`、`MANIFEST_VERSION` |
| `backend/app/api/v1/agent_rules.py` | 项目规则读写（`/projects/{id}/agent-rules`）与提示词发布/版本 `_validate`（`/prompts`） |
| `backend/app/schemas/ingest.py` | 字段级约束事实源：Field description、`DefectCardIn` 严格校验、422 |
| `backend/app/api/ingest/actions.py` | `action.detail`（`view=compact/full`），字段清单取自 OpenAPI schema |
| `backend/app/api/ingest/whoami.py` | 下发 `rules` / `rulesHash` / `rulesSource` / `layers` / `actions` |
| `backend/app/services/requirement_queue.py` | 工单验收、rework 原因码、`MAX_NEW_PER_TICKET` 与 `ticket_new_limit` |
| `backend/tests/prompts/` | 渲染输出快照（rules / tools / 场景） |
| `backend/tests/test_prompt_contract.py` | 契约护栏：key 集合、core 集合、快照、占位符渲染 |
| `backend/tests/test_prompt_snapshots.py` | 场景模板快照测试 |
| `backend/tests/test_agent_prompts.py`、`test_agent_rules.py` | 分层、`resolve_rules`、动作与工具一一对应 |
| `frontend/src/components/ProjectAgentRulesSection.tsx`、`PromptEditorSection.tsx` | 项目补充规则与平台接入契约页面文案 |
| `docs/arch-gate.md`、`docs/size-gate.md` | 两道门禁的规则与基线流程 |
