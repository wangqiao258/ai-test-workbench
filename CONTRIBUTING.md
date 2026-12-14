# 贡献指南

感谢参与。本仓库对每个 PR 跑两道门禁（arch-gate / size-gate）和一套 CI，
本文件说明怎么在本地一次过掉它们，以及撞到门禁时该改什么。

规则细则在 `docs/arch-gate.md`、`docs/size-gate.md`；给 AI 编码代理的一页纸入口是 `AGENTS.md`。
如果只想把服务跑起来，看 `README.md` 的「快速开始」。

## 环境要求

Python >= 3.11（CI 用 3.12）、Node.js >= 18（CI 用 22）、PostgreSQL 15。

## 本地起服务

```bash
# 后端
cd backend
python -m venv .venv
pip install -e ".[dev]"
cp .env.example .env        # Windows 用 copy；改 DATABASE_URL、JWT_SECRET
alembic upgrade head
uvicorn app.main:app --reload --port 8000

# 前端
cd frontend
npm install
npm run dev                 # http://127.0.0.1:5173，/api 与 /ingest 已代理到 8000
```

需要带数据库的集成测试时（CI 的 integration job 就是这一套）：

```bash
cd backend
DATABASE_URL=postgresql+psycopg://aitest:aitest@127.0.0.1:5432/aitest \
JWT_SECRET=ci-only-secret-0123456789abcdef \
AITEST_RUN_INTEGRATION=1 pytest --cov=app.services --cov-report=term-missing --cov-fail-under=55
```

## 提交前必须跑的命令（与 CI 同一份实现）

```bash
ruff check backend
cd backend && pytest
cd frontend && npm run build

# 两道门禁必须从仓库根执行（arch-gate 需要同时看到 backend/ 与 frontend/）
python backend/tests/architecture/size_rules.py --root . --budget backend/size_budget.json
python backend/tests/architecture/arch_rules.py --root . --baseline backend/arch_baseline.json
```

装上本地钩子后，arch-gate / size-gate / ruff 会在 `git commit` 时自动跑（约 2 秒）：

```bash
pip install pre-commit && pre-commit install
```

## 两道门禁分别管什么

| | arch-gate | size-gate |
|---|---|---|
| 管 | 结构是否正确 | 熵是否在减少 |
| 会拦 | 跨层 import、契约字段漂移、跨文件重复代码 | 未使用导出、孤儿文件、超限文件/函数、超长行、死端点 |
| 基线 | 全 0，零容忍 | 存量债务，只降不升 |
| 文档 | `docs/arch-gate.md` | `docs/size-gate.md` |

**size-gate 不统计总行数。** 不要为了"省行数"删注释、删空行、把多行合成一行——
那不会让任何指标变好，只会让代码更难读。

五条分层约束（arch-gate 的硬规则）：

1. `api/` 不得横向 import 其他 `api/` 模块
2. `services/` 不得 import `api/`
3. `core/` 不得 import `services/` 或 `api/`
4. `db/` 不得 import `services/` 或 `api/`
5. 路由函数是薄适配器：参数校验 + 调 service + 返回，不写查询编排

## 撞到门禁时怎么办

| 规则 | 正确做法 | 错误做法 |
|---|---|---|
| SIZE020 文件超 600 行 | 按职责拆文件 | 调大门禁阈值 |
| SIZE021 函数超 60 语句 | 拆函数 | 压成更少的行 |
| SIZE022 未使用导出 | 删除，或补上真正的引用方 | 加 `_` 前缀绕过 |
| SIZE023 孤儿文件 | 接进 import 链，或删除 | 让测试 import 它来"保命" |
| SIZE010 端点无人调用 | 前端补调用；确属外部契约则登记白名单 | 把白名单调大 |
| SIZE008/009 测试变少 | **加测试** | 删测试（永远不允许） |
| SIZE015 指纹不匹配 | 用 `--update-budget` 重新生成 | 手改 JSON 后提交 |

### 需要放宽 size-gate 基线时

只有当新功能确实引入了外部契约（例如新增一个由 AI agent / 第三方调用的 ingest 端点）才允许放宽，
并且必须写明理由——没有理由的调大会被工具直接拒绝：

```bash
python backend/tests/architecture/size_rules.py --root . \
  --budget backend/size_budget.json --update-budget --reason "<为什么必须放宽>"
```

提交后 `Budget Audit` 会把这次放宽记进 PR 的 job summary（留痕，当前不阻断合并）。

**不要手改** `backend/size_budget.json`、`backend/size_budget.json.lock`、`backend/arch_baseline.json`
（sha256 指纹锁会拦），也**不要改** `size_rules.py` 里的阈值来让计数归零，
**不要**在 `arch_baseline.json` 里加抑制条目来"修"违规——修代码才是修。

## PR 流程

1. 从最新的 `main` 拉分支，一个 PR 只做一件事。
2. 按 `.github/pull_request_template.md` 填全：新增的每段代码被谁引用、删掉了什么、门禁自检结果。
   「被谁引用」答不上来的代码，这次就该删掉。
3. CI 会对每个 PR 跑：
   - `CI`：后端 ruff + pytest、带 PostgreSQL 15 的集成测试（`app.services` 覆盖率不低于 55%）、
     从零执行 `alembic upgrade head`、前端 `npm run build`
   - `Architecture Gate`、`Size Gate`：上面两道门禁
   - `Budget Audit`：仅在改动基线 / 阈值 / CODEOWNERS 时触发，记录放宽理由
4. 合并到 `main` 后 `Release Tag` 会自动递增 patch 版本并创建 Release，版本号来自 git tag。

## 目录速览

```
backend/app/            api/ 路由 · services/ 业务 · core/ 基础设施 · db/ 数据访问
backend/tests/architecture/   两道门禁的实现与自检（改这里等于改规则）
frontend/src/           React 18 + TypeScript
docs/                   arch-gate.md · size-gate.md · archive/（历史实施记录，勿按此实施）
scripts/                ci/ 预算审计 · deploy/ 部署与版本校验
```
