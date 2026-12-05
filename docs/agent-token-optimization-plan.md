# AI 接入 Token 收益优化实施计划

## 1. 背景

2026-12-03 在 zz-Mock 项目完成了一次完整业务流程测试：

1. `whoami` 读取平台能力；
2. 读取需求队列、分段读取超大需求文档、读取关联用例；
3. 查询接口资产、生成 3 条 pytest 用例；
4. 调用本地 Mock SUT 执行，得到 16 条请求证据；
5. 上传运行记录与 1 条发现，写回平台。

流程可用，但模拟 AI 的外部读取约 **34.2KB，约 9.2k tokens**（按 3.7 B/token 估算，不含模型推理与对话本身）。主要成本集中在动作参数、OpenAPI 兜底读取和请求体构造上，仍有较大压缩空间。

## 2. 度量基线

### 2.1 本次流程读取

| 阶段 | 响应大小 | 约 tokens | 说明 |
|---|---:|---:|---|
| whoami（`view=brief&steps=...`） | 5,876B | 1,588 | 21 条规则约占 4KB |
| 需求读取（next + 2 次 search + associations） | 5,433B | 1,468 | 文档正文共 727,520 字符 |
| 动作详情（upload_run + write_analysis） | 11,032B | 2,982 | 返回完整 OpenAPI operation |
| SUT OpenAPI（平台无接口资产时的兜底） | 8,537B | 2,307 | 项目 `operations=0` |
| operations + catalog claim | 285B | 77 | claim 返回 3 个 new |
| 写入响应 + `read_run_stats` | 1,641B | 444 | |
| pytest 输出 | 1,441B | 389 | 完整 traceback |
| **合计** | **34,245B** | **约 9.2k** | |

### 2.2 未优化时的对照

| 场景 | 大小 | 约 tokens | 本次做法 |
|---|---:|---:|---|
| 整篇需求文档 `mode=full` | 1,504,009B | 约 40 万 | 2 次 search，约 600 tokens |
| 关联用例全量（1 万条） | 约 1.3MB | 约 35 万 | limit=5，2,660B |
| whoami 全量 | 10,373B | 2,803 | brief+steps，5,876B |

结论：分段读取、关联摘要、whoami 过滤已经生效；下一阶段重点不再是“防止读全量”，而是压缩每次都要读的固定说明与请求示例。

## 3. 收益点总览

| 优先级 | 收益点 | 现状成本 | 预计收益 | 改动面 |
|---|---|---|---:|---|
| P0 | action.detail 精简视图 | 7.1KB + 3.9KB | -2.5～3k tokens/流程 | 后端小改 + 提示词 |
| P1 | OpenAPI 导入与项目就绪度 | 8.5KB/流程 | 首次持平，后续 -2k tokens/流程 | 后端小改 + 流程 |
| P1 | HAR 优先、运行体内联交换下沉 | 7.5KB 运行 payload | -1.5～2k 输出 tokens/流程 | 提示词 + 测试脚本 |
| P2 | whoami 分区与规则缓存 | 规则约 4KB/次 | -1k tokens/重复读取 | 后端小改 |
| P2 | 需求 search 返回完整小节 | 需 2 次调用 | -0.2～0.4k tokens/流程 | 后端小改 |
| P0 | pytest 输出精简 | 1.4KB | -0.3k tokens/流程 | 仅提示词 |

目标：单次业务流程读取从 **9.2k** 降到 **约 4.1k tokens**（P0+P1+P2 完成后），生成侧再降约 **1.8k tokens**。

## 4. 实施进度

- [x] P0-1 `action.detail` 增加 compact 视图，whoami 详情链接已切换
- [x] P0-2 提示词约定 pytest 使用 `-q --tb=line`，只读失败摘要
- [x] P1-1 whoami 增加 readiness，operations 为空时提示 `write_openapi`
- [x] P1-2 提示词改为 HAR 优先，运行体不再内联整份交换
- [x] P2-1 whoami 支持 `sections` 分区与 `rulesHash`
- [x] P2-2 需求详情支持 `mode=section` 整节读取

验证：27 个集成测试通过；体量 8794/8794；ruff 通过。

## 5. 分阶段任务

### P0：动作详情精简与执行输出（1 个 PR）

#### P0-1 `action.detail` 增加紧凑视图

现状：`GET /ingest/v1/actions/{step}` 直接返回解析后的完整 OpenAPI operation，`upload_run` 7,086B、`write_analysis` 3,946B，AI 实际只需要请求体字段清单。

方案：

- 增加 `view=compact`，默认保持 `full`，不破坏现有调用。
- compact 只返回：`step`、`method`、`path`、`scope`、`description`、`query`、`requestExample`、`fields`。
- `fields` 从 requestBody schema 提取，最多两层，包含字段名、类型、是否必填、枚举值，不含描述。
- `whoami` 返回的动作详情链接统一改为 `.../actions/{step}?view=compact`。
- 提示词增加规则：需要参数先读 compact；只有 compact 不足时才读 full。

预计：动作详情从 11KB 降到约 0.8KB，单流程节省约 **2.8k tokens**。

涉及文件：

- `backend/app/api/ingest/actions.py`
- `backend/app/api/ingest/whoami.py`（detail 链接）
- `backend/app/core/prompts/agent_prompts.json`
- `backend/tests/integration/test_workbench_flows.py`

验收：

- compact 响应小于 2KB，字段覆盖 `upload_run` 的 run/cases/analysis 顶层字段；
- full 视图内容与当前一致；
- 使用 compact 可以完成一次运行上传。

#### P0-2 执行输出约定

- 在提示词中约定：pytest 使用 `-q --tb=line`，只读取失败摘要；完整日志留在本地文件。
- 预计 pytest 输出从 1.4KB 降到 0.3KB。

验收：

- 流程测试只读取不超过 500B 的执行摘要；
- 失败用例的 nodeid、异常类型、关键断言仍可写入 findings。

### P1：接口资产与证据上传（1～2 个 PR）

#### P1-1 项目就绪度与 OpenAPI 导入指引

现状：zz-Mock 的 `openapi_doc=0`、`operation=0`，`find_operations` 返回空，AI 只能读取 SUT 的 `/openapi.json`（8,537B），且容易猜路径。

方案：

- `whoami` 增加 `readiness`：
  ```json
  {"openapiDocs": 0, "operations": 0, "testRepo": false, "entries": 1}
  ```
- 当 `operations=0` 时返回 `suggested: ["write_openapi"]`，提示先导入 SUT OpenAPI。
- 提示词增加：接口资产为空时，先 `write_openapi` 导入一次，再 `find_operations`；不要每次会话重新读取 SUT 文档。
- 导入后，流程使用 `find_operations` 摘要与 `operation_detail`，不再读取完整 OpenAPI。

预计：首次导入仍有一次读取；之后每次流程节省约 **2k tokens**。

验收：

- zz-Mock 导入后 `find_operations` 能返回接口摘要；
- 后续流程不出现 SUT `/openapi.json` 读取；
- `testRepo=false` 时明确提示先配置测试仓库，catalog 只做 claim。

#### P1-2 HAR 优先，运行体只保留用例摘要

> 2026-12-05 决策更新：改为「紧凑 exchanges 优先」——由测试脚本直接生成 `cases[].exchanges`（原始 headers/body，不脱敏），HAR 降为可选排障附件，避免 AI 读取 HAR 正文。

现状：3 条用例、16 条交换内联进 run，payload 7,500B。

方案：

- 提示词与工具说明改为：默认先上传不含 exchanges 的 run，再按 nodeid 上传 HAR 附件，轮询 `job_status`，最后写 analysis。
- 只有无法生成 HAR 时，才在 `cases[].exchanges` 内联少量关键交换。
- 测试脚本直接生成 HAR 文件并上传，不把 HAR 内容读入模型上下文。

预计：run payload 从 7.5KB 降到约 1KB，单流程节省约 **1.8k 输出 tokens**；交换越多收益越大。

验收：

- 3 条用例的 run payload 小于 1.5KB；
- HAR 解析任务 `succeeded`，发现能按 exchange_index 取证。

### P2：会话读取与需求检索（1 个 PR）

#### P2-1 whoami 分区与规则缓存

现状：whoami brief 5.9KB，其中规则约 4KB；同一会话重复读取会重复消耗。

方案：

- 增加 `sections=project,actions,rules,layers`，默认全部返回。
- 重复读取推荐 `sections=project,actions`，只取项目与动作清单。
- whoami 返回 `rulesHash`（规则集合的短哈希）；客户端可据此判断是否需要重新读取规则。
- 提示词明确：规则只在会话开始时读一次。

预计：重复 whoami 从约 1.6k tokens 降到约 0.4k，单会话节省约 **1k tokens**。

验收：

- `view=brief&sections=project,actions` 响应小于 1KB；
- 自定义规则修改后 `rulesHash` 变化。

#### P2-2 需求 search 返回完整小节

现状：`mode=search` 只返回命中行前后各 1 行，本次需要第二次搜索才能拿到验收标准。

方案：

- 增加 `mode=section`：定位命中行，向后扩展到同级或更高级标题，最多 4,000 字符。
- 或在 search 响应中返回 `matchLine`，便于直接 `mode=chunk` 续读。
- 默认行为保持不变，AI 优先使用 `mode=section`。

预计：少一次调用，节省约 **0.2～0.4k tokens**。

验收：

- 一次 `mode=section&q=场景 42.1` 能返回 42.1～42.3 完整验收标准；
- 响应不超过 3KB。

## 6. 度量与验收

固定复用本次场景：zz-Mock、超大文档 42 章、3 条用例、16 条交换、1 条发现。

每个 PR 合并前后记录：

- whoami、需求读取、动作详情、接口资产、写入响应、执行输出六类字节数；
- 总读取 tokens 与生成 tokens；
- 运行上传 payload 字节数；
- 是否出现多读、重读或兜底读取。

建议在集成测试中增加两条体积断言：

- `actions/upload_run?view=compact` < 2KB；
- `whoami?view=brief&steps=...&sections=project,actions` < 1.5KB。

目标值：

| 阶段 | 单流程读取 | 生成侧 |
|---|---:|---:|
| 基线 | 9.2k tokens | 约 3.8k |
| P0 完成 | 约 6.4k | 约 3.5k |
| P1 完成 | 约 4.3k | 约 1.8k |
| P2 完成 | 约 4.1k | 约 1.8k |

## 7. 约束与风险

- **体量门禁**：`backend/app` 当前 8,794/8,794 行，前端 9,396/9,398 行。新增代码必须在同一 PR 内通过删除或压缩抵消；提示词/actions JSON 不计入行数。
- **端点预算**：`/ingest/v1` 当前 26/28，本计划只增加查询参数，不新增端点。
- **兼容性**：所有新参数默认关闭或保持原行为；compact/section 为显式选项，避免影响既有 AI 接入。
- **版本号**：提示词与动作清单变更时同步提升 `PROMPT_VERSION` / `MANIFEST_VERSION`。
- **HAR 异步**：上传后必须轮询 `job_status`，解析失败时回退到内联交换。
- **规则缓存**：通过 `rulesHash` 判断失效，禁止仅按时间缓存。

## 8. 上线顺序

1. P0-1 action compact + P0-2 pytest 输出约定：收益最大、改动最小。
2. P1-1 readiness + OpenAPI 导入：先补项目资产，后续流程立即受益。
3. P1-2 HAR 优先：降低运行上传体积。
4. P2-1 whoami sections + rulesHash：降低重复会话成本。
5. P2-2 search section：优化长文档检索体验。

每个阶段单独 PR、单独复测，按上表记录收益，未达到目标时不进入下一阶段。
