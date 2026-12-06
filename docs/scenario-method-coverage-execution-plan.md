# P5：业务场景 × 验证手段 覆盖执行方案

> 版本：v1.0（2026-12-06）
> 状态：待评审
> 关系：P1–P4 解决了 finding 章节关联、证据卷宗、risk 文档和三轴统计；本文把**主覆盖轴**从“接口/用例数”改为“业务场景 × 验证手段”。
>
> 一句话：**场景是业务规则，手段是证明角度；覆盖单位是“场景 × 手段”的格子。平台编译场景、推导手段、算缺口、发工单、验收证据、规则判 finding；AI 只补没满的格子，只跑本单用例。**

---

## 0. 结论先行

1. 覆盖单位不是接口，不是用例数，也不是“一个场景一条用例”，而是 **`(业务场景, 验证手段)` 格子**。
2. 一个业务场景可以有多种验证手段：接口契约、数据结果、权限/租户、边界异常、负向输入、幂等、一致性、UI 流程。
3. 每个格子配置 `min_cases / max_cases`；一个格子可以要多条用例，例如权限格子需要“低权限账号”和“跨租户 token”两条。
4. 平台只对 **未覆盖、覆盖不足、已失效** 的格子派工单；格子已满足就永远不再找 AI。
5. 工单一次只给一个格子，带：场景、已有用例、缺口变体、quota、runScope、验收标准。AI 看不到全局统计、finding 队列和整篇需求。
6. AI 用自己的框架写用例并只跑 runScope；平台不执行、不适配框架、不引入 runner。
7. 平台按场景的 `then` 自动生成/初筛 finding，人工终审；AI 没有 findings 读取和评审动作。
8. 现有 365 条用例是资产，不是每轮都重跑；只跑新增、hash 变化、失败、过期、operation 变化的增量。

---

## 1. 问题与目标

### 1.1 现状

- 两份需求文档：后台管理 110 章节、小程序 19 章节。
- 365 条用例，章节映射 100%，但大量用例是接口级校验。
- AI 每轮拿到全局统计（用例数、待评审 finding、覆盖率），容易转去“汇报/评审”而不是“补测试”。
- 重复生成、重复执行、全量回归浪费 token。

### 1.2 根因

| 根因 | 表现 |
| --- | --- |
| 覆盖单位错 | 接口/用例数不能证明业务规则 |
| 统计暴露 | AI 看到总数和 pending findings，转向总结和评审 |
| 无场景层 | 用例与需求章节只有“弱关联”，没有证明哪条业务规则 |
| 无缺口粒度 | 只能按用例数判断“少”，无法判断“缺哪种证明” |
| 无增量 scope | AI 倾向跑全量或重复用例 |
| AI 有评审权 | findings 读接口和动作把 AI 拉进评审循环 |

### 1.3 目标

- 建立“需求章节 → 业务场景 → 验证手段 → 用例 → 证据”的可计算账本。
- 平台自动计算缺口格子并生成工单；AI 只补缺口。
- 平台内评判 finding；AI 不参与评审。
- 平台保持轻量：不执行测试、不适配框架。
- 单次 AI 上下文只包含一个格子所需信息。

### 1.4 非目标

- 不做平台 runner。
- 不兼容/封装 pytest、Tavern、Playwright、Postman 等框架。
- 不让 AI 读整篇需求或全量日志。
- 不把“用例数”当覆盖 KPI。
- 不做需求文本的全自动语义理解；场景编译允许人工校准。

---

## 2. 核心概念

| 概念 | 定义 |
| --- | --- |
| 需求章节 | 现有 `RequirementDoc` 的 leaf section，带稳定 `nodeKey` 和 `section_hash` |
| 业务场景 | 从章节中编译出的原子业务规则：actor / given / when / then / business_rule |
| 验证手段 | 证明该场景的角度：contract / data / permission / boundary / negative / idempotency / consistency / ui |
| 格子 | `(业务场景, 验证手段)`，配置 required / min_cases / max_cases / status |
| 覆盖 | 格子内“已验证用例数”达到 min_cases，且章节 hash 未变化 |
| 缺口工单 | 平台针对未满足格子发出的执行契约，含 quota、runScope、验收标准 |
| runScope | 本工单只允许执行/上传的 nodeid 集合 |
| 需求编译 | 平台把需求章节转换为业务场景和方法矩阵的过程，按 section_hash 缓存 |
| 场景失效 | 章节 hash 变化、用例失败、用例过期，导致格子从 verified 降级 |

---

## 3. 覆盖模型

### 3.1 场景

场景必须原子化，建议字段：

```json
{
  "scenario_key": "a1b2c3d4e5f6",
  "requirement_id": "后台管理_需求文档",
  "section_key": "38076e8f0b38",
  "section_title": "标签管理/查询条件",
  "title": "跨租户同名标签不可见",
  "given": "租户 A 和租户 B 都有同名标签“重点客户”",
  "when": "租户 A 按名称“重点”查询标签",
  "then": "只返回租户 A 的标签，不出现租户 B 的数据",
  "business_rule": "标签查询必须受租户隔离约束",
  "source": "rule|llm|human",
  "required": true
}
```

- `scenario_key = sha1(section_key + 归一化 title)[:12]`，标题稳定则 key 稳定。
- 一个 leaf section 可编译出 1–8 个场景；超出上限需人工合并。
- 场景不直接对应某个接口；它对应需求里的业务规则。

### 3.2 验证手段

| method | 证明什么 | 典型证据 |
| --- | --- | --- |
| contract | 接口/页面契约：状态码、业务码、结构 | exchange |
| data | 业务数据结果、落库/状态变化 | exchange + 后续查询 |
| permission | 角色/权限/租户隔离 | 不同 token 的 exchange |
| boundary | 分页、数量、长度、最大值、空结果 | exchange 变体 |
| negative | 非法输入、不存在、重复、校验失败 | exchange |
| idempotency | 重复提交/重放不产生副作用 | 两次 exchange + 数据查询 |
| consistency | 多步骤/跨服务数据一致 | 多次 exchange |
| ui | 页面/菜单/交互可见性与流程 | exchange + 截图 artifact |

### 3.3 格子

```json
{
  "scenario_key": "a1b2c3d4e5f6",
  "method": "permission",
  "required": true,
  "min_cases": 2,
  "max_cases": 3,
  "status": "partial",
  "verified_cases": 1,
  "total_cases": 1
}
```

- `min_cases` 是“至少几条独立验证”，不是“至少几条用例代码”。
- `max_cases` 防止无限注水。
- 同一格子内允许多条用例覆盖不同角色、数据、状态。

### 3.4 状态机

格子：

```
uncovered -> partial -> verified
     ^          |          |
     |          v          v
     +------- stale <------+
                 |
                 v
              waived
```

- `uncovered`：verified_cases = 0
- `partial`：0 < verified_cases < min_cases
- `verified`：verified_cases >= min_cases 且无失效
- `stale`：章节 hash 变化 / 关联用例失败 / 超过有效期
- `waived`：人工接受，不再派单

场景：

- `uncovered`：任一 required 格子 uncovered
- `partial`：任一 required 格子 partial/stale
- `verified`：所有 required 格子 verified/waived

### 3.5 必需手段推导

默认规则，可按项目覆盖：

| 条件 | 必需手段 |
| --- | --- |
| 所有场景 | contract（1–2）、data（1–3） |
| 场景/章节含“权限、角色、租户、越权、隔离、admin” | permission（1–3） |
| 写操作：新增、修改、删除、提交、导入、审批 | idempotency（1–2）、consistency（1–2） |
| 含“分页、数量、长度、为空、最大、最小、上限、重复” | boundary（1–3） |
| 含“非法、无效、不存在、校验、必填、异常” | negative（1–2） |
| 含“页面、菜单、展示、交互、跳转” | ui（1–2） |
| `requirement.kind=risk` | permission + negative + data（至少 2 条权限/负向） |

- 不是每个场景都套全部手段。
- 人工可在矩阵 UI 把某格设为 optional/waived，或调整 min/max。
- 默认单场景总用例上限 8，超出需人工 waiver。

### 3.6 计数与验证

一个用例计入格子 verified，需要同时满足：

1. `case_scenario_marker` 声明了该 `(scenario, method)`；
2. 最近一次 run 的 `last_status=passed`；
3. 用例关联的章节 hash 与当前 `section_hash` 一致；
4. 最近运行在有效期内（默认 14 天，可配置）；
5. 有符合 method 要求的证据（exchange/artifact）。

失败、过期、hash 不一致的用例计入 `total_cases`，但不计入 `verified_cases`。

---

## 4. 数据模型

> 迁移文件不计入体量预算；模型代码优先放入现有 `asset.py` / `analysis.py`，避免新增 app 文件（后端文件预算 87 已满）。

### 4.1 `scenario`

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id | UUID | 主键 |
| project_id | UUID | 项目 |
| requirement_external_id | String(128) | 需求 ID |
| section_key | String(32) | 章节 key |
| section_hash | String(32) | 编译时章节 hash |
| scenario_key | String(32) | 稳定场景 key |
| title | String(255) | 场景标题 |
| given / when / then | Text | 场景结构 |
| business_rule | Text | 业务规则 |
| source | String(16) | rule/llm/human |
| required | Boolean | 是否必需 |
| status | String(16) | active/stale/merged |
| created_at / updated_at | DateTime | 时间 |

唯一约束：`(project_id, requirement_external_id, scenario_key)`。

### 4.2 `scenario_method`

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id | UUID | 主键 |
| project_id | UUID | 项目 |
| scenario_id | UUID | 场景 |
| method | String(16) | 验证手段 |
| required | Boolean | 是否必需 |
| min_cases | Integer | 最少验证数 |
| max_cases | Integer | 最多用例数 |
| status | String(16) | uncovered/partial/verified/stale/waived |
| created_at / updated_at | DateTime | 时间 |

唯一约束：`(scenario_id, method)`。

### 4.3 `case_scenario_marker`

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id | UUID | 主键 |
| project_id | UUID | 项目 |
| case_id | UUID | 用例 |
| scenario_id | UUID | 场景 |
| method | String(16) | 验证手段 |
| source | String(16) | declared/inferred/human |
| confidence | Integer | 0–100 |
| created_at | DateTime | 时间 |

唯一约束：`(case_id, scenario_id, method)`。

保留现有 `case_requirement_marker` 不变，形成“需求章节 → 场景 → 用例”的双层关联。

### 4.4 `work_ticket`

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id | UUID | 主键 |
| project_id | UUID | 项目 |
| ticket_no | String(32) | 展示编号 |
| type | String(24) | author_cell / rerun_cells / import_contract |
| requirement_external_id | String(128) | 需求 |
| section_key | String(32) | 章节 |
| scenario_id | UUID | 场景 |
| method | String(16) | 验证手段 |
| status | String(16) | open/claimed/submitted/accepted/rework/expired/cancelled |
| quota | Integer | 本单最低新增验证数（不是用例数上限） |
| run_scope | JSON | 允许执行的 nodeid |
| acceptance | JSON | 验收规则 |
| claimed_by_token_id | UUID | 领取令牌 |
| lease_until | DateTime | 租约 |
| attempts | Integer | 尝试次数 |
| run_id | UUID | 交卷 run |
| created_at / updated_at | DateTime | 时间 |

唯一约束：`ticket_no`；同一 `(scenario_id, method)` 同时只允许一个 open/claimed ticket。

### 4.5 `finding` 扩展

新增可空字段：

- `scenario_id` UUID
- `method` String(16)
- `expected_source` String(16)，例如 scenario/method/case

用途：

- 平台自动生成 finding 时写入场景和手段；
- 人工评审按场景聚合；
- 需求变更时定位受影响 finding。

### 4.6 迁移与索引

- 新增一张 Alembic 迁移，创建四张表并加 finding 字段。
- 索引：`scenario(project_id, requirement_external_id)`、`scenario_method(scenario_id)`、`work_ticket(project_id, status)`、`case_scenario_marker(case_id)`。
- 迁移中不编译场景、不生成工单；场景编译与回填放在独立脚本/管理动作，便于人工校准和回滚。
- 迁移必须支持空库和存量库，downgrade 可回退。

---

## 5. 需求编译

### 5.1 输入

- `Requirement.content_md`
- leaf section 的 `section_key`、`section_hash`、标题、正文、行号
- 可选的 `requirement.kind`（business/risk）

### 5.2 规则抽取（默认）

按顺序处理 leaf section 正文：

1. 去掉标题、代码块、SQL、示例块、纯链接。
2. 按换行、`。`、`；`、编号、项目符号、表格行切分候选句。
3. 保留含业务谓词的句子：
   `支持|仅|必须|不得|不允许|需要|应当|当|如果|则|返回|展示|隐藏|校验|限制|上限|默认|同步|更新|删除|绑定|解绑`。
4. 归一化为场景：
   - `given`：前置条件/上下文/表格表头；
   - `when`：动作句；
   - `then`：`则/返回/展示/不得/应` 后的结果句；
   - `business_rule`：场景核心约束。
5. 合并同义/重复句子；单 section 上限 8 个场景。
6. 无法结构化的 section，整体作为一个场景，`source=rule`。

### 5.3 LLM 辅助（可选）

- 仅对规则抽取置信度低、正文长的 section 使用。
- 每个 `section_hash` 只编译一次，结果缓存；不进入测试 AI 上下文。
- 输出必须符合 JSON Schema；校验失败回退到规则抽取。
- 结果标记 `source=llm`，人工 UI 可编辑/合并/删除。

### 5.4 版本与失效

- 场景保存编译时的 `section_hash`。
- 章节内容变化：
  - 未变化场景保留；
  - 新增内容生成新场景；
  - 消失场景标记 `stale/merged`；
  - 关联用例从 verified 降级，进入重跑/重写工单。
- 需求更新后只处理受影响场景，不重编译整篇。

### 5.5 人工校准

矩阵 UI 支持：

- 新增/编辑/合并/拆分场景；
- 开关 required；
- 调整 min_cases/max_cases；
- 把某格标为 waived；
- 把某条用例手工绑定到格子。

---

## 6. 用例映射与回填

### 6.1 catalog 声明

`CaseIn` / catalog 请求增加：

```json
{
  "nodeid": "后台管理_需求文档/test_tag_query.py::test_cross_tenant",
  "scenarios": [
    {"scenario_key": "a1b2c3d4e5f6", "method": "permission"}
  ]
}
```

- 一条用例可声明多个 `(scenario, method)`，但同一格子内的用例必须提供不同验证角度或数据变体。
- 未声明时，平台按用例名/tags/operation 推断，`source=inferred`、`confidence` 标记。

### 6.2 推断规则（存量回填）

| 用例信号 | method |
| --- | --- |
| 名称含 login/forbidden/403/permission/tenant/越权 | permission |
| 名称含 invalid/missing/400/422/500/not_found | negative |
| 名称含 page/size/limit/empty/max/min | boundary |
| 名称含 repeat/idempotent/duplicate_submit | idempotency |
| 名称含 page/menu/ui/display | ui |
| 默认 | contract + data |

场景匹配：

1. 章节只有 1 个场景 → 该 section 用例全部映射到该场景；
2. 多场景 → 用例标题/正文与场景 title/business_rule 关键词重叠度；
3. 置信度低于阈值 → 进入人工确认队列，不自动计入 verified。

### 6.3 防重复

- 指纹重复：catalog 直接拒绝。
- 同格子已满足 min_cases：不再派 author 工单；新增用例只能以 `extend` 方式补断言，或人工 waiver。
- 同格子超过 max_cases：拒绝新增，要求合并/替换。
- 一个场景总用例超过上限：转人工评审。

---

## 7. 工单协议

### 7.1 生成优先级

每次工单验收后重算：

1. `import_contract`：场景依赖的 operation 尚未导入，且没有契约。
2. `author_cell`：required 格子 `uncovered`，quota = min_cases。
3. `author_cell`：required 格子 `partial`，quota = min_cases - verified_cases。
4. `rerun_cells`：格子 `stale`，只重跑受影响用例。
5. `none`：所有 required 格子 verified/waived。

同一格子只允许一个未完成工单。

### 7.2 工单结构

```json
{
  "ticketId": "T-20261206-001",
  "type": "author_cell",
  "requirement": "后台管理_需求文档",
  "sectionKey": "38076e8f0b38",
  "sectionTitle": "标签管理/查询条件",
  "scenario": {
    "key": "a1b2c3d4e5f6",
    "title": "跨租户同名标签不可见",
    "given": "租户 A 和租户 B 都有同名标签“重点客户”",
    "when": "租户 A 按名称“重点”查询标签",
    "then": "只返回租户 A 的标签，不出现租户 B 的数据"
  },
  "missingMethod": "permission",
  "variantHints": ["低权限账号查询", "跨租户 token 查询"],
  "minCases": 2,
  "maxCases": 3,
  "quota": 2,
  "existingCases": [
    {
      "nodeid": "...test_tag_query_ok",
      "name": "标签名称模糊查询",
      "method": "contract",
      "lastStatus": "passed"
    }
  ],
  "operations": ["GET /admin-api/scrm/tag/page"],
  "file": "后台管理_需求文档/test_admin_scrm_tag_bizline_team.py",
  "runScope": ["<新 nodeid 1>", "<新 nodeid 2>"],
  "acceptance": {
    "minNewCases": 2,
    "maxNewCases": 3,
    "methods": ["permission"],
    "evidence": "each_case_has_exchange",
    "commitRequired": true,
    "noDuplicate": true
  },
  "leaseMinutes": 30
}
```

### 7.3 领取与租约

- `GET /ingest/v1/tickets/next`：
  - 当前令牌已有 claimed ticket → 返回同一张，并续租；
  - 无 → 取最高优先级 open ticket，置 claimed；
  - 没有 → 204。
- 租约默认 30 分钟；过期回收，`attempts += 1`。
- 同一令牌不能同时持有两张 ticket。
- 建议复用现有 `/requirements/next` 端点路径改为 `/tickets/next`，保持 ingest 端点数量不变。

### 7.4 隐式交卷

不新增 `submit` 端点，避免端点预算膨胀：

1. AI 先 catalog 登记新用例（带 scenario/method）；
2. AI 上传 run，payload 增加 `ticket_id`；
3. 平台在 run 入库事务中验收：
   - ticket 属于当前项目/令牌，且状态 claimed；
   - run 的 `started_at` 晚于领取时间；
   - run cases 与 runScope 完全一致，无 ticket 外用例；
   - 新用例已 catalog 且带 scenario/method；
   - 新用例均有证据；
   - 指纹不重复、格子不超 max；
   - 章节 hash 未变化（rerun 单除外）；
   - 覆盖计数有增量，或 stale 用例已重跑。
4. 通过 → ticket `accepted`，更新格子；
5. 不通过 → run 仍保存，ticket `rework`，响应返回 `reworkReasons`；
6. `attempts >= 3` → `expired`，转人工。

### 7.5 端点与预算

- 移除 `GET /ingest/v1/requirements/next`（或原路径改造为 `/tickets/next`），ingest 端点数量保持 24。
- 不新增 `submit` 端点；交卷由 run 上传隐式完成。
- 现有 `runs/{id}/analysis` 在 Phase 2 移除；AI 不再调用，也不再存在该入口。
- 如果必须保留旧 `requirements/next` 兼容，可在项目级 `coverage_mode` 下并行，但只保留一个周期。

---

## 8. AI 协议与权限

### 8.1 whoami

删除：

- `work.pendingFindings`
- `work.requirements`
- `work.operations`
- `work.next` 中的 review 分支
- 全局覆盖率、用例数、finding 数

只保留：

```json
{
  "ticket": {
    "id": "T-...",
    "type": "author_cell",
    "scenarioTitle": "...",
    "missingMethod": "permission",
    "quota": 2,
    "runScope": ["..."],
    "leaseUntil": "..."
  },
  "auth": "token",
  "project": {...}
}
```

没有 ticket 时 `ticket=null`。

### 8.2 actions

删除/隐藏：

- `list_pending_findings`
- `read_finding`
- `read_defect`
- `write_analysis`（Phase 2；Phase 1 可保留但不在流程中）

保留/新增：

- `next_ticket`
- `requirement_detail`（只允许 section，不返回整篇）
- `find_operations` / `operation_detail`
- `write_catalog`（带 scenario/method）
- `upload_run`（带 ticket_id、runScope）
- `read_run_case` / `read_exchange`（仅 runScope）

### 8.3 提示词

核心规则：

- 你是执行工，不是项目经理。
- 一次只处理一张 ticket；没有 ticket 就停止。
- 只补 ticket 指定的 `(scenario, method)`；quota 是最低验证条数，不是用例数上限，变体可拆成多条用例，最多到 maxCases。
- 只跑 runScope；禁止全量回归。
- 不读整篇需求，只读场景和局部上下文。
- 不读全量日志，只看本单失败摘要。
- 不写测试总结，不评审 finding。
- 交卷必须带新 run、commit、exchange。

### 8.4 权限

- findings 读接口改用人工 scope（如 `findings:read`），AI 令牌不授予。
- AI 令牌保留：`assets:read`、`catalog:write`、`specs:write`、`runs:write`、`runs:read`（仅运行/证据）。
- ticket 接口绑定项目令牌，不新增独立 scope 或使用 `catalog:write` 组合。
- 人工 JWT 才能访问评审、waiver、统计面板。

### 8.5 上下文预算

- 需求上下文：只给场景 + 该场景涉及的操作，不给整篇。
- 已有用例：只给目标格子 + 相邻格子的 nodeid/name/method，不给 365 条。
- 日志：只给 runScope 内失败摘要（建议 `-q --tb=line`）。
- 单 ticket 新增用例上限：默认 3。
- 禁止 AI 输出“测试完成/总结/覆盖率报告”。

---

## 9. 平台评判 finding

### 9.1 自动生成

对于 ticket 验收 run 中的失败用例：

- `expected` = 场景 `then` + method 期望；
- `actual` = run_case.error 或关键 exchange 摘要；
- `evidence` = 该用例 exchanges；
- `scenario_id` / `method` = 当前格子；
- `requirement_section_key` = 场景章节；
- `scope` = 需求 kind 对应 section/risk。

不要求 AI 写 analysis。

### 9.2 规则初筛

| 规则 | 动作 |
| --- | --- |
| 无 exchange/artifact | 拒绝为 finding，ticket rework |
| 场景/方法不存在 | 拒绝 |
| 指纹/场景/方法重复 | 聚类到已有 finding |
| expected/actual 缺失 | 用场景 then 补齐 expected；actual 用 run error |
| risk 场景 | 默认 major/critical，人工确认 |
| 失败与场景无关 | 人工标记 false-positive |

### 9.3 人工终审

- 现有 FindingsPanel 增加场景/方法列和筛选。
- 支持批量 confirm/reject/false-positive。
- 现有 28 条待评审：
  - 平台规则先初筛；
  - 人工在 UI 清理；
  - AI 不读取、不评审。

### 9.4 AI 不再评审

- 移除 findings 读接口和 actions。
- 移除 `write_analysis` 的 AI 入口（Phase 2）。
- 评审只发生在平台 UI。

---

## 10. 增量执行

### 10.1 runScope

- author_cell：只包含本单新用例 nodeid。
- rerun_cells：只包含受影响用例 nodeid：
  - 章节 hash 变化；
  - 上次 failed/error；
  - 超过 14 天；
  - operation 变化；
  - 场景/方法变更。
- import_contract：不执行用例，只上传契约。

### 10.2 验收

- run cases 必须是 runScope 子集，且执行并通过的用例数不少于 quota；未执行的登记用例不阻塞验收。
- 出现 ticket 外用例 → rework。
- 新用例无证据 → rework。
- 用例未在 catalog 登记 → rework。
- 用例未提交到测试仓库 → rework。

### 10.3 框架无关

- 平台不关心命令、框架、语言。
- AI 负责把自己的测试选择能力映射到 runScope。
- 平台只认 nodeid、run、case、exchange。
- 如果框架无法精确选择，AI 可本地跑更多，但只允许上传 runScope 内的用例；平台不接受 scope 外数据。

---

## 11. 前端矩阵

### 11.1 需求页

在现有 `RequirementSection` 右侧栏增加“场景矩阵”：

- 行：业务场景；
- 列：验证手段（contract/data/permission/boundary/negative/idempotency/consistency/ui）；
- 单元格：`verified/min` + 状态色；
- 点击单元格：列出用例、证据、当前 ticket。

复用现有 `rail-section`、`rail-link`、`count-pill`，不新增 CSS。

### 11.2 工单板

- 位置：Inbox 或需求页侧栏。
- 状态：open / claimed / rework / accepted / expired。
- 展示 ticket 号、场景、方法、quota、租约、attempts。
- 人工可取消/waive。

### 11.3 评审页

- FindingsPanel 增加场景、方法、expected 来源。
- 支持按场景聚合查看多个方法的失败证据。

### 11.4 人工校准

- 编辑场景、合并/拆分、开关 required、调整 min/max。
- 手工绑定用例到格子。
- waived 操作。

---

## 12. 迁移、回填与回滚

### 12.1 迁移

- 新表 + finding 字段。
- 项目级 `coverage_mode`（legacy/scenario），用于试点和回滚。
- 迁移不计入体量预算。

### 12.2 场景编译试点

- 先选一个最近有业务变更的章节（如「标签管理/查询条件」）。
- 规则抽取 → 人工校准 → 生成矩阵。
- 确认场景粒度、method 推导、min/max 默认值。

### 12.3 用例回填

- 按 6.2 推断场景和方法。
- 高置信度自动写入 `case_scenario_marker`；
- 低置信度进入人工队列；
- 不回写/不删除现有 `case_requirement_marker`。

### 12.4 回滚

- 项目 `coverage_mode=legacy`：恢复旧队列/whoami 行为。
- 保留新表，不删除数据。
- 旧 `requirements/next` 在回滚期可用。
- 迁移 downgrade 只删新表/字段，不影响现有用例和 finding。

---

## 13. 分阶段实施

### Phase 0：场景-手段账本（不派 AI）

- [ ] 新增 `scenario` / `scenario_method` / `case_scenario_marker` / `work_ticket` 表与迁移
- [ ] 项目级 `coverage_mode` 开关
- [x] 规则场景编译器（试点章节）
- [x] method 推导规则与默认 min/max
- [x] 存量用例场景/方法回填（试点）
- [x] 需求详情接口返回场景矩阵（复用现有 requirement 详情，不新增 v1 端点）
- [x] 前端需求页场景矩阵（复用 rail 样式）
- [ ] 人工校准：编辑/合并/waive
- [x] 门禁：ruff、pytest、size、arch、frontend build

> 落地取舍（2026-12-06）：场景与方法矩阵按需求内容实时编译，不持久化 `scenario` / `scenario_method`；Phase 1 只持久化 `case_scenario_marker` 与 `work_ticket`。因此 `coverage_mode` 与人工校准未实现。

**验收**：试点章节能看到“场景 × 手段”矩阵，空格子/不足格子清晰可见；现有用例不重跑、不修改。

### Phase 1：缺口工单 + AI 协议

- [x] `requirements/next` 改造为 `tickets/next`（ingest 端点数量不变）
- [x] 工单生成优先级与租约
- [x] catalog 增加 scenarios/method 字段与重复门禁
- [x] run 增加 `ticket_id`、runScope 校验、隐式交卷
- [x] whoami 去掉 work 统计
- [x] AI actions 去掉 findings/review，新增 next_ticket
- [x] 提示词升级：执行工协议、禁止总结、只跑 runScope
- [x] AI scope 调整：findings 读接口只给人工
- [x] 集成测试：缺权限格子派单、补 2 条后关闭、重复/越界被拒
- [x] 门禁全套

**验收**：一个场景缺 permission 时，AI 只收到该格子工单；补足 quota 后不再派单；AI 不再看到全局统计和 finding 队列。

### Phase 2：平台评判 + 移除 AI 评审

- [x] 失败场景用例自动生成 finding（expected=then）
- [x] 规则初筛：证据、场景、重复、字段完整性
- [x] 人工评审 UI 增加场景/方法
- 移除/隐藏 AI `write_analysis` 和 findings 读入口
- [ ] 现有 28 条 finding 规则初筛 + 人工清理
- [x] 集成测试：失败场景自动出 finding、无证据 rework
- [x] 门禁全套

> 落地取舍（2026-12-06）：Bug Contract v1 直接删除 AI analysis 端点与 `analysis:write` scope；findings 只由失败 ticket run + 场景 + 证据生成。历史 finding 迁移为 `expected_source=legacy`，不自动删除。

**验收**：AI 不调用任何评审接口；失败场景自动进入平台评审队列；finding 的 expected 来自场景。

### Phase 3：全量场景 + 预算与失效

- [x] 全量编译 110 + 19 章节（实时编译，不落库）
- [ ] 场景/方法人工校准
- [x] 章节 hash 变化只失效相关场景
- [ ] 单场景/单格子 cap、attempts、waiver（cap 与 attempts 已做，waiver 待做）
- [ ] 场景覆盖 dashboard（仅人工）
- [x] 旧队列/统计代码删除或压缩
- [x] 门禁全套

**验收**：需求变更只重跑受影响场景；单场景不会无限扩；AI 上下文始终只有一个格子。

---

## 14. 门禁与体量预算

### 14.1 每次改动

```bash
cd backend
.venv/Scripts/python -m ruff check .
.venv/Scripts/python -m pytest --color=no
.venv/Scripts/python tests/architecture/size_rules.py --root . --budget size_budget.json

cd ..
python backend/tests/architecture/arch_rules.py --root . --baseline backend/arch_baseline.json

cd frontend
npm run build
```

集成测试用临时 PostgreSQL，不能 TRUNCATE 线上库：

```bash
AITEST_RUN_INTEGRATION=1 pytest tests/integration/test_workbench_flows.py -q
```

### 14.2 预算约束

| 预算 | 当前 | 约束 |
| --- | --- | --- |
| backend/app LOC | 8792 | 只降不升；新增行必须等量删除 |
| backend/app files | 87 | 不新增文件；必要时合并/删除旧模块 |
| frontend/src LOC | 9187 | 新增矩阵需替换旧覆盖 UI，净增控制在 0 |
| frontend styles | 4983 | 复用现有 class，不新增 CSS |
| /api/v1 endpoints | 47 | 不新增；矩阵数据复用 requirement/case 现有响应 |
| /ingest/v1 endpoints | 24 | 用 tickets/next 替换 requirements/next，数量不变 |
| public functions | 192 | 新服务函数用私有命名，删除旧公开函数抵消 |

### 14.3 替换策略

- `requirement_queue.py` 的统计/队列逻辑替换为 ticket 选择，删除旧字段输出。
- `whoami.py` 的 `work` 组装替换为 ticket 摘要。
- `ingestion.py` 的 analysis 入口在 Phase 2 移除或隐藏。
- `RequirementSection.tsx` 的现有覆盖 rail 替换为场景矩阵，不新增文件。
- 新模型放入现有 `asset.py` / `analysis.py`；新 schema 放入 `query.py` / `ingest.py`。
- 迁移不计行数；场景编译/回填脚本尽量合并进现有 scripts，注意 250 行预算。

---

## 15. 风险与对策

| 风险 | 对策 |
| --- | --- |
| 场景编译质量差 | 先试点 + 人工校准；规则抽取为主，LLM 仅辅助 |
| 场景过细/过多 | 单 section 上限 8；合并同义；人工 merge |
| 矩阵爆炸 | 按场景属性推导 required；不是全场景 × 全手段 |
| 存量用例回填错 | confidence + 人工确认；不删除原有关联 |
| AI 仍写接口级用例 | 工单给业务规则和 then；验收检查场景/方法声明和证据 |
| AI 重复生成 | 指纹 + 格子 + max_cases 三重门禁 |
| AI 跑全量 | runScope 硬校验，scope 外用例 rework |
| AI 写总结/评审 | 删除 findings 动作、提示词禁止、无 submit 只有 run |
| finding 自动判错 | 规则初筛 + 人工终审；低置信度不进 finding |
| 需求变更导致大量失效 | section_hash 精确失效；只处理受影响场景 |
| 体量预算超限 | Phase 0 就开始替换旧队列/统计代码；每阶段跑 size |
| 平台过重 | 不引入 runner、不引入框架适配、不加执行依赖 |

---

## 16. 验收标准

1. 试点章节能看到每个场景的 8 类手段矩阵，空格/不足/已验证状态准确。
2. 一个场景缺 permission 时生成 1 张工单，quota = min - verified，不是固定 1。
3. AI 上下文只有该场景、已有用例、runScope，没有全局统计、finding 队列、整篇需求。
4. 重复指纹、已满足格子、超 max_cases、scope 外 run 均被拒绝，且不进入执行。
5. 失败场景用例自动生成 finding，expected 来自场景 then，actual 来自 run/证据。
6. AI 无 findings 读接口、无评审动作、无“测试完成/总结”输出。
7. 需求章节变更只失效相关场景，不触发全量回归。
8. 365 条存量用例默认不重跑，除非 hash 变化、失败、过期或 operation 变化。
9. 平台不执行测试、不适配框架、无 runner。
10. 全套门禁通过，体量预算不增长。

---

## 17. 明确不做

- 平台 runner。
- 平台适配 pytest / Tavern / Playwright / Postman。
- AI 读整篇需求、全量日志、全量用例。
- AI 评审 finding。
- 把用例数作为覆盖 KPI。
- 全量回归。
- 为“覆盖率”无限生成用例。

---

## 18. 附录

### 18.1 method 默认配置

| method | required 默认 | min | max |
| --- | --- | --- | --- |
| contract | 是 | 1 | 2 |
| data | 是 | 1 | 3 |
| permission | 按关键词 | 1 | 3 |
| boundary | 按关键词 | 1 | 3 |
| negative | 按关键词 | 1 | 2 |
| idempotency | 写操作 | 1 | 2 |
| consistency | 写操作 | 1 | 2 |
| ui | 页面场景 | 1 | 2 |

### 18.2 ticket 状态机

```
open -> claimed -> submitted -> accepted
  |        |          |
  |        v          v
  +---- expired <-- rework
```

- `submitted` 仅用于显式提交方案；默认隐式交卷可跳过。
- `rework` 回到 `open` 前保留 attempts。
- `attempts >= 3` → `expired` + 人工。

### 18.3 场景状态机

```
active -> stale -> active（重新编译）
   \-> merged
```

### 18.4 关键接口

| 接口 | 变化 |
| --- | --- |
| `GET /ingest/v1/tickets/next` | 新增/替换 requirements/next |
| `POST /ingest/v1/catalog` | 增加 scenarios/method |
| `POST /ingest/v1/runs` | 增加 ticket_id；隐式交卷 |
| `GET /ingest/v1/whoami` | 去 work 统计，只返回 ticket |
| `GET /ingest/v1/findings` | 仅人工 scope，AI 不可用 |
| `POST /ingest/v1/runs/{id}/analysis` | Phase 2 移除或隐藏 |
| `GET /api/v1/projects/{id}/requirements/{rid}` | 增加场景矩阵数据 |

---

## 19. 待确认决策

1. 试点章节：建议「标签管理/查询条件」或最近有业务变更的章节。
2. method 默认集合：是否保留 8 类，还是先收敛为 contract/data/permission/boundary 四类。
3. 场景编译：规则优先 + LLM 辅助，还是先纯规则人工校准。
4. 交卷：隐式（run 上传）还是显式 `tickets/{id}/submit`；默认隐式以保端点预算。
5. `write_analysis`：Phase 2 直接移除，还是保留为人工/兼容入口。
6. 项目级 `coverage_mode` 试点周期和回滚窗口。
