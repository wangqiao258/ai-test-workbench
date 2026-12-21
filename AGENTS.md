# AGENTS.md

给 AI 编码代理的一页纸入口。**先读这一页，比读完整套文档快。**

## 提交前必须跑的四条命令（与 CI 完全相同）

```bash
ruff check backend
cd backend && pytest
cd frontend && npm run build
# 两道门禁，本地跑的和 CI 跑的是一份实现
python backend/tests/architecture/size_rules.py --root . --budget backend/size_budget.json
python backend/tests/architecture/arch_rules.py --root . --baseline backend/arch_baseline.json
```

`pre-commit install` 之后 arch-gate / size-gate / ruff 会自动跑（约 2 秒）。

## 两道门禁分别管什么

| | arch-gate | size-gate |
|---|---|---|
| 管 | 结构是否正确 | 熵是否在减少 |
| 会拦 | 跨层 import、契约字段漂移、跨文件重复代码 | 未使用导出、孤儿文件、超限文件/函数、超长行、死端点 |
| 基线 | 全 0，零容忍 | 存量债务，只降 |
| 文档 | `docs/arch-gate.md` | `docs/size-gate.md` |

**size-gate 不统计总行数。** 所以不要为了"省行数"删注释、删空行、把多行合成一行
—— 那不会让任何指标变好，只会让代码更难读。

## 五条分层约束（arch-gate 的硬规则）

1. `api/` 不得横向 import 其他 `api/` 模块（跨路由耦合）
2. `services/` 不得 import `api/`（依赖方向反转）
3. `core/` 不得 import `services/` 或 `api/`
4. `db/` 不得 import `services/` 或 `api/`
5. 路由函数是薄适配器：参数校验 + 调 service + 返回，不写查询编排

## 撞到门禁时的正确反应

| 规则 | 正确做法 | 错误做法 |
|---|---|---|
| SIZE020 文件超 600 行 | 按职责拆文件 | 调大 `CAPS` |
| SIZE021 函数超 60 语句 | 拆函数 | 压成更少的行 |
| SIZE022 未使用导出 | 删除，或补上真正的引用方 | 加个 `_` 前缀绕过 |
| SIZE023 孤儿文件 | 接进 import 链，或删除 | 让测试 import 它来"保命" |
| SIZE010 端点无人调用 | 前端补调用；确属外部契约则登记白名单 | 把白名单调大（会被审批拦） |
| SIZE008/009 测试变少 | **加测试** | 删测试（永远不允许） |
| SIZE015 指纹不匹配 | `--update-budget` 重新生成 | 手改 JSON 后提交 |

基线确实必须放宽时（例如新功能真的引入了外部契约）：

```bash
python backend/tests/architecture/size_rules.py --root . \
  --budget backend/size_budget.json --update-budget --reason "<为什么必须放宽>"
```

`Budget Audit` 会把这次放宽记进 job summary（留痕，不阻断）。无理由的调大仍会被
工具直接拒绝——想放宽必须写成 `--reason`，而且会出现在 PR 的检查页里。

## 不要做的事

- 不要手改 `backend/size_budget.json`、`backend/size_budget.json.lock`、
  `backend/arch_baseline.json`（sha256 指纹锁会拦，且审批查不到理由）
- 不要改 `size_rules.py` 里的 `CAPS` 来让计数归零（阈值是规则，改动要过 CODEOWNERS）
- 不要为了过门禁而删注释、合并代码行（行数已不是指标）
- 不要在 `arch_baseline.json` 里加抑制条目来"修"违规（零容忍基线，修代码才是修）
- 不要改名或删除提示词 rule key，不要手改 `backend/tests/prompts/*.txt` 快照（见 `docs/prompt-contract.md`）

## 文档索引

| 需要什么 | 去哪读 |
|---|---|
| 架构约束的规则与理由 | `docs/arch-gate.md` |
| 减法门禁的指标口径、阈值、基线流程 | `docs/size-gate.md` |
| 平台提示词分层、准入标准与修改流程 | `docs/prompt-contract.md` |
| 接口接入协议（ingest / 证据上传） | `README.md` 的「AI 接入」 |
| 本地起服务、初始化账号 | `README.md` 的「快速开始」 |
| 历史实施记录（已归档，勿按此实施） | `docs/archive/` |
