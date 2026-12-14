# 测试契约实现清单

> 目标：把“需求章节 → 用例 → 证据 → 覆盖”做成可校验、可追溯的闭环。
>
> 原则：**AI 的自由在“怎么测”，平台的强制在“怎么声明、怎么证明、怎么关联、怎么计数”；平台不负责复现。**
>
> 用法：完成一项把 `[ ]` 改成 `[x]`，并在该项末尾补日期或 PR。

---

## 0. 已完成（前半段）

- [x] 需求按 Markdown 标题拆成稳定 `nodeKey`，不拆成多条 Requirement（2026-12-05）
- [x] 叶子章节识别、章节字符数、章节内容 hash（`section_hash`）
- [x] 队列输出 `mappedNodes / verifiedNodes / unverifiedNodes / thinNodes`
- [x] 覆盖深度：`thinNodes` + `nextAction=expand_cases`
- [x] 章节内容变化：hash 不匹配时验证失效，队列转 `run_cases`
- [x] 队列优先级：`generate_cases > run_cases > expand_cases > review_findings > none`
- [x] `whoami.work.requirements` 输出 `needCases / needRun / needExpand`
- [x] 用例 `scope`：`section / document / risk / exploratory / operation`
- [x] `scope=section` 必须带 `需求ID#nodeKey`，否则 422
- [x] 章节 key 不存在时 422 `unknown_section`
- [x] `scope=risk/operation` 的 run 用例必须带 exchanges，否则逐条 `evidence_required`
- [x] `CaseOut.scope` 暴露给前端；运行证据对横切/风险用例显示“横切”
- [x] 提示词 v2026-12-05.9：写入 scope、expand_cases、risk 证据要求
- [x] 测试：本地 `118 passed`；VM 临时库 38 项集成测试通过
- [x] 门禁：Ruff、架构门禁、体量门禁、前端构建

---

## 1. Finding 精确关联到需求章节（P1）

### 1.1 数据模型与迁移

- [x] `finding` 增加 `requirement_section_key`（String(32)，默认空）
- [x] `finding` 增加 `scope`（String(16)，默认空）
- [x] 新增 Alembic 迁移，并在迁移中回填存量 finding：
  - 按 `finding.nodeid + requirement_external_id` 匹配 `test_case` 的章节 marker；
  - 取第一个章节 key 写入 `requirement_section_key`；
  - `scope` 从对应 `test_case.scope` 继承
- [x] 迁移在空库和存量库都能执行；downgrade 可回退

**验收**：迁移后随便查一条原本有章节关联的 finding，`requirement_section_key` 非空。

### 1.2 上报与校验

- [x] `FindingIn` 增加 `scope`
- [x] `requirement_id` 支持 `需求ID#nodeKey`：
  - 解析出 doc ID 和 section key；
  - 用 `RequirementDoc` 校验 key，不存在返回 422 `unknown_section`；
  - 裸需求 ID 仍按文档级处理
- [x] regression/duplicate 未显式提供 chapter/scope 时继承根 finding
- [x] `_upsert_analysis` 写入 `requirement_section_key` 和 `scope`
- [x] reviewed finding 的不可改写比较加入这两个字段
- [x] 提示词说明 finding 的 `requirement_id` 可以带 `#nodeKey`

**验收**：`POST /runs/{id}/analysis` 传 `DOC#key`，数据库和详情接口都能看到章节 key；传错误 key 返回 422。

### 1.3 API 与前端

- [x] `FindingBaseOut` / `FindingOut` 增加 `scope`、`requirement_section_key`
- [x] occurrence 和 root finding 映射都填充这两个字段
- [x] 前端 contracts/types/mappers 增加对应字段
- [x] `EvidencePanel` 关联需求优先级：
  1. `activeFinding.requirementSectionKey`
  2. `testCase.requirementRefs` 的章节
  3. 文档级 fallback
- [x] 横切/风险 finding 显示“横切”，章节 finding 显示章节标题

**验收**：从运行证据点“关联需求”，落到 finding 所属小节，而不是文档第一行。

### 1.4 提示词与测试

- [x] 提示词版本升级，补充 finding 章节关联规则
- [x] 集成测试：`DOC#key` 写入并回读
- [x] 集成测试：错误 key 422
- [x] 集成测试：regression 继承根 finding 的章节
- [x] 前端构建 + 体量门禁

---

## 2. 证据卷宗（P2）

目标：让你在证据面板里能直接回答四个问题，不依赖平台复现。

- 关联什么需求：需求 ID + 章节标题/路径，点击跳小节
- 预期是什么：`expected` 与 `actual` 并排展示
- 为什么认为是 bug：`summary`、`root_cause`、`impact`、`type`、`severity`
- 原始数据包：证据链中每一步的原始 request/response headers、body、status、耗时、日志

实现项：

- [x] `EvidencePanel` 增加“断言卡”：expected / actual / root_cause / impact
- [x] finding 类型、严重度、状态在断言卡中展示
- [x] 证据链按 `evidence` 索引顺序展示，标出“关键/验证”步骤
- [x] 原始请求/响应保持不脱敏，headers/body 原样展示
- [x] 日志可折叠，不挤占证据主区域
- [x] 空证据/无 finding 时保持清晰提示
- [x] 不新增 CSS 类，复用现有 `panel`、`raw-block`、`count-pill` 等
- [x] 前端构建 + 体量门禁

**验收**：打开一条失败 finding，不离开证据页就能看到：需求章节、预期/实际、bug 判断依据、原始包。

**明确不做**：不生成复现命令、不校验环境变量、不展示“一键复现”按钮。

---

## 3. Risk 文档化（P3）

目标：安全、越权、租户隔离等横切测试有明确归属，不再挂业务文档第一行。

- [x] `Requirement` 增加 `kind`：`business / risk`，默认 `business`（2026-12-05）
- [x] 迁移与回填：现有需求全部 `business`（2026-12-05）
- [x] 需求 API / schema 暴露 `kind`（2026-12-05）
- [x] 需求列表显示 kind 标识；章节大纲、覆盖统计复用现有逻辑（2026-12-05）
- [x] 队列项增加 `kind`；业务覆盖与风险覆盖分开统计（2026-12-05）
- [x] `scope=risk` 校验：必须关联 `kind=risk` 的需求章节（2026-12-05）
- [x] 现有安全审计用例迁移到 risk 文档（2026-12-05）
- [x] 证据面板对 risk finding 跳 risk 文档章节（2026-12-05）
- [x] 提示词补充 risk 文档使用方式（2026-12-05）
- [x] 集成测试：risk 文档创建、章节关联、队列分组（2026-12-05）

**验收**：安全审计用例点“关联需求”，落到 risk 文档的具体章节；业务覆盖率不被横切测试虚增。

---

## 4. 三轴覆盖（P4）

- [x] 需求轴：business 需求章节覆盖（已有）（2026-12-05）
- [x] 风险轴：risk 需求章节覆盖（2026-12-05）
- [x] 接口轴：OpenAPI operation 覆盖（2026-12-05）
- [x] `operations=0` 时把 `import_contract` 作为缺口，而不是直接 `none`（2026-12-05）
- [x] `case_operation_marker` 统计 operation 覆盖（2026-12-05）
- [x] `work.next` 汇总三轴；任一必需轴有缺口就不能 `none`（2026-12-05）
- [x] 队列/详情增加 `kind` 和三轴覆盖字段（2026-12-05）
- [x] 前端增加覆盖矩阵视图（需求/风险/接口）（2026-12-05）
- [ ] （可选）人工接受覆盖深度/风险，避免 `expand_cases` 无限循环
- [x] 集成测试：三轴缺口都能阻止 `next=none`（2026-12-05）

**验收**：需求章节全覆盖但 operation 未导入时，`work.next` 仍提示 `import_contract`，不会误报完成。

---

## 明确不做

- 平台执行测试
- Replay Contract：命令、环境变量、一键复现
- 强制 AI 使用固定测试框架
- 把复现环境管理搬进平台

---

## 实现约束

- 后端体量预算：`backend/app` 8792 行，新增行必须等量删减
- 前端体量预算：`frontend/src` 9187 行，新增需等量删减
- ingest 端点预算：24 个；优先复用现有端点，不新增
- 迁移文件不计入体量预算
- 每次改动跑完整门禁：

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

集成测试需要临时 PostgreSQL：

```bash
AITEST_RUN_INTEGRATION=1 pytest tests/integration/test_workbench_flows.py -q
```

---

## 进度

- 前半段：已完成
- P1 Finding 章节关联：20 / 20
- P2 证据卷宗：8 / 8
- P3 Risk 文档化：10 / 10
- P4 三轴覆盖：9 / 10（人工接受为可选项，未实现）
- P5 场景 × 手段：Phase 0–2 已完成；Phase 3 除人工校准/waiver/dashboard 外完成

## 变更记录

- 2026-12-05：创建清单；前半段标记完成。
- 2026-12-05：P1 完成。finding 支持 `DOC#nodeKey`、章节/scope 继承与回填，证据面板优先跳 finding 章节；提示词升级 `2026-12-05.10`。
- 2026-12-05：P2 完成。证据页复用 `FindingReport` 展示结论/影响/预期 vs 实际/根因，证据链按发现步骤排序；无新增 CSS。
- 2026-12-05：P3 完成。需求增加 `kind`，新建「平台安全审计」risk 文档并迁移 23 条安全/风险用例与 9 条 finding；`scope=risk` 强制关联风险章节，队列按业务/风险分开统计；提示词升级 `2026-12-05.11`。
- 2026-12-05：P4 完成（可选人工接受未做）。三轴覆盖进入 `requirements/next` 与 `whoami.work`：operations=0 时 `next=import_contract`，接口未覆盖或风险章节缺口时不收敛 `none`；前端增加覆盖矩阵；提示词升级 `2026-12-05.12`。
- 2026-12-06：P5 Phase 0 完成。需求详情返回「业务场景 × 验证手段」实时矩阵；场景按章节内容编译，不落库；用例按声明或名称推断计入格子；前端需求页渲染矩阵。
- 2026-12-06：P5 Phase 1 完成。`tickets/next` 替换 `requirements/next`；新增 `work_ticket` / `case_scenario_marker`；catalog 绑定 ticket 与格子、写 runScope；run 带 `ticket_id` 隐式验收，scope 外/无证据/失败/章节哈希变化均 rework；whoami 改为 `workTicket`；AI actions 移除 findings/review/analysis；提示词升级 `2026-12-06.1`。
- 2026-12-06：P5 Phase 2 完成。失败格子自动生成 finding（expected 来自场景 then，actual 来自 run/证据，聚类同场景同手段）；finding 增加 scenarioKey/method/expectedSource；评审 UI 显示验证格子；旧 analysis 端点保留兼容但不再暴露给 AI。
- 2026-12-06：Bug Contract v1 完成。删除 AI analysis 写入端点、`AnalysisIn/FindingIn` 与 `analysis:write` scope；findings 只由失败 ticket run + 场景 + 证据生成；finding 新增 `report`（版本/步骤/环境/复现/失败签名），旧 finding 标记 `legacy`；无场景失败只留在 run/evidence，不生成 bug。
- 2026-12-07：证据页单源化。finding 只在评审抽屉展示，证据区只保留断言/交换/日志；finding actual 改为业务码/HTTP 状态，summary 不再拼接 actual，report 增加 observed；提示词升级 `2026-12-07.2`。
- 2026-12-07：缺陷报告卡 v1。AI 的 `cases[].verification` 改为缺陷报告卡（title/steps/actual/expected/severity，environment/analysis 可选）；平台生成环境/复现率/附件并校验实际结果；评审抽屉用缺陷报告替换验证格子与 AI 取证；提示词升级 `2026-12-07.3`。
- 2026-12-07：缺陷报告卡后端强制。`CaseIn.verification` 改为严格 `DefectCardIn`（title/steps/actual/expected/severity，extra=forbid），旧 hypothesis/control/variant/difference/confidence 与超长文本直接 422；失败用例缺卡 rework `defect_missing`，actual 与抓包业务码/错误不一致 rework `defect_actual_mismatch`；提示词升级 `2026-12-07.5`。
- 2026-12-07：工单重跑更新 finding。同一 ticket+case 的 finding 已存在但 run 不同（rework 后重跑）时不再跳过，而是用新 run 的缺陷报告和证据就地更新 finding，避免“AI 已写入但新 run 看不到报告”。
- 2026-12-08：版本同步与部署校验。`scripts/deploy/sync-version.sh` 先 `git fetch --tags` 再同步 `version.env`；`check-version.sh` 校验 HEAD 有 tag 且版本一致；`update-vm.sh` 更新 main 后等待 Release Tag、校验版本再重启服务，避免代码已更新但界面仍显示旧版本。
- 2026-12-14：证据区「关键/验证」标记只在证据是请求子集时渲染；平台生成的 finding 把全部交换记为证据，原先每行都带标记等于没有标记。用例覆盖列表由「加载更多」改为页码分页（默认每页 20 条，可选 10/20/50/100，支持跳转到指定页，筛选后回到第一页）。
- 2026-12-14：部署脚本对齐实际布局。`update-vm.sh` 的仓库路径改为 `/opt/ai-test-workbench`，重启目标改为 `ai-test-workbench.service`（runner 仅在已启用时重启），并补上此前缺失的前端重建：构建到 `dist.new` 再原子切换，保留 `dist.prev` 供回滚；git 与构建改以仓库属主身份执行。`sync-version.sh` / `check-version.sh` 的默认仓库路径同步修正。
