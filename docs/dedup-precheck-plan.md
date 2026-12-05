# 用例前置查重改造计划

状态：进行中（P1 部分已开始）
最后更新：2026-12-03

## 1. 问题与结论

现象：重复生成、重复执行同一场景。

根因不是单点，而是三层叠加：

1. **覆盖不一致**：catalog / run 会写指纹，spec 上传创建用例时不写；历史数据没有回填机制。
2. **比对太弱**：只按 `nodeid` 或 `fingerprint` 做等值匹配；`fingerprint = 归一化(name + tags)`，改名、改 tag、同名不同场景都会误判。
3. **闸门太晚**：strict 只在 run 上传时拦截，用例已经生成并执行；advisory 只回提示，不阻止生成。

本次改造把闸门前移到**生成之前**，strict 只作为最后兜底。

## 2. 现状基线（2026-12-03 部署库快照）

> 这些数字是**一次只读统计的快照**，不是代码里的常量，也不是产品指标。换项目、换部署库都必须重新计算；代码中的指纹按 case 写入时动态计算。

| 项目 | 用例数 | 有指纹 | 重复指纹组 |
|---|---:|---:|---:|
| OpenProject | 263 | 263 | 1（4 行） |
| TrapSUT 团队任务与结算（AI 测试） | 124 | 124 | 0 |
| zz-Mock 多轮业务验证（评测 11292108） | 4 | 4 | 0 |
| aaaa | 0 | 0 | 0 |
| **合计** | **391** | **391** | **1** |

其他快照指标：

| 指标 | 当前值 | 说明 |
|---|---:|---|
| 指纹来源 | legacy 243 / catalog 129 / spec 19 | 0 条 NULL |
| 同名用例组 | 58 组 / 118 行 | 同名不代表同场景，需要候选而不是自动合并 |
| 项目策略 | 3 advisory / 1 strict | advisory 为默认 |

复算方式（只读）：

```sql
select p.name, count(tc.id) as total, count(tc.fingerprint) as with_fp
from project p left join test_case tc on tc.project_id = p.id
group by p.id, p.name;
```

结论：**存量指纹覆盖不是主要问题，比对逻辑和闸门位置才是。**

## 3. 目标与非目标

目标：

- 生成前就能拿到“这个需求下已有哪些用例”，避免先写正文/先执行。
- `catalog mode=claim` 返回候选与匹配原因，而不只是 `reuse/new`。
- 所有写入路径指纹一致；已有 nodeid 也能发现冲突。
- advisory 默认；strict 只约束机器写入，作为兜底。

非目标：

- 不自动删除、不自动合并存量用例。
- 不做基于 LLM 的语义查重。
- 不把指纹当唯一键（同名不同场景会误合并）。

## 4. 设计：三层闸门

```
生成前：需求用例名册 + claim 候选  -> 复用或只生成 new（省 token / 执行时间）
写入时：catalog 指纹守卫          -> advisory 提示 / strict 拦截或复用
执行后：run 上传守卫              -> 最后兜底，不再承担省 token 职责
```

关键词：**先给候选，再让 agent 决策；身份（nodeid）与相似度（fingerprint）分离。**

## 5. 阶段任务（完成一项勾一项）

### P0 基线与观测

- [x] 只读统计指纹覆盖率、重复指纹组、同名组、项目策略
- [x] 明确“不自动删除/不自动合并”的原则
- [ ] 增加可观测指标：claim 命中率、重复生成率、每新增用例 token 成本
- [x] 指纹覆盖率/重复组改成按项目动态指标（已挂 `/ingest/v1/whoami` 的 `dedup` 字段），不再依赖一次性 SQL 快照

### P1 指纹一致性

- [x] spec 保存/上传时计算并写入 fingerprint（复用 `_case_fingerprint`）
- [x] 增加指纹归一化单测（`tests/test_case_fingerprint.py`）
- [x] 压缩 `archive_spec_cases` 等冗余写法，保持体量门禁不增长
- [x] 回填 NULL 指纹：新增迁移 `b0c1d2e3f4a5`（现网 0 行，迁移为 no-op；CI 从零迁移覆盖）
- [x] 已有 nodeid 更新时检测指纹冲突，并在 catalog 的 `duplicates` 中标记
- [ ] 指纹算法版本化（`fp_v1` → `fp_v2`）：当前 v1 冻结，待算法变更时引入，不在本次实施
- [x] 明确 tags 归一化规则：requirements 是独立字段，spec 的 requirement mark 不会进入 tags，暂无易变标识需要剔除

### P2 Claim 前置查重（核心）

- [x] claim 增加 `match`：`nodeid` / `fingerprint` / `batch` / `none`
- [x] claim 批内去重：同一批里同指纹的后续项返回 `reuse`，指向首个计划 nodeid
- [x] claim 不写库、不要求正文（集成测试断言 claim 后 cases 总数仍为 0）
- [x] advisory / strict 行为保持：claim 只读；strict 的 catalog 写入仍复用已有 nodeid
- [x] 生成前候选改由 P3 的 `associations.cases` 名册承担，claim 只保留精确匹配 + 批内去重
- [ ] 并发幂等：catalog 写入按 `project_id + fingerprint` 加事务锁；唯一约束待清洗存量后评估

### P3 生成前上下文

- [x] 扩展 `GET /ingest/v1/requirements/{id}/associations`：增加 `cases`（CaseOut：nodeid/name/fingerprint/last_status/last_run_at）与 `case_total`
- [x] 复用现有 `limit`（默认 20，最大 100）；`offset` 暂缓，当前项目用例规模可一次取完
- [x] 不新增端点：复用既有 associations，避免突破 ingest 端点预算（28）
- [x] 代码行等量删减：移除 `DefectBundleOut.finding` 冗余副本作为对价（finding 仍可按 ID 读取）

### P4 流程与提示词

- [x] 生成前先 claim：只提交“计划用例名 + tags + requirements”，拿到结果后再写正文
- [x] 只有 `new` 才生成；`reuse` / `batch` 直接复用
- [x] prompt 版本升级到 `2026-12-03.1`；README 更新 claim / match / associations 用法
- [ ] strict 项目：catalog 写入需携带 claim 记录/令牌（可选，需评估）

### P5 验证与上线

- [x] 单测：指纹归一化；集成测试扩展 claim `match` / 批内去重 / associations cases
- [x] 门禁：ruff / pytest / size / arch（本地全绿）
- [x] CI 集成测试通过（claim match / 批内去重 / associations cases）
- [x] PR #81 已合并（026ad1d）
- [x] 部署完成：迁移 b0c1d2e3f4a5，后端 health 200；OpenAPI 已包含 caseTotal / existing_nodeid
- [ ] 观察一周：重复生成率、token 成本、误报率（需要真实 AI 调用样本）

## 6. 约束

- 体量门禁只能降不能升：backend/app 8794 行、公开函数 197、ingest 端点 28、v1 端点 47。
- 优先扩展现有端点，不新增端点；新增代码必须在同一 PR 做等量删减。
- 不自动删除/合并存量数据；涉及数据变更必须迁移 + 备份。
- 指纹算法变化必须版本化，禁止静默重算。

## 7. 验收指标

- claim 命中率（reuse / 总 claim）有基线并持续提升。
- 重复指纹组数量停止增长；现有 4 行误报组人工确认后处理。
- 抽样 20 个需求任务，对比“改造前/后”的生成用例数与 token 消耗。
- strict 项目不出现“生成并执行后才被拒”的重复用例。

## 8. 待决策

1. 候选用 nodeid 列表（省代码）还是完整对象（name/status/score，信息更全）。
2. P3 的用例名册放在 `associations` 还是单独分页端点（单独端点会突破预算）。
3. 是否为指纹增加 DB 唯一约束（需先清洗现有 4 行重复指纹）。
4. strict 是否要求 claim 令牌（能证明先 claim，但增加调用复杂度）。
