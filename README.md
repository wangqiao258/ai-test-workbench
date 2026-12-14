# AI 协同测试工作台

[![CI](https://github.com/wangqiao258/ai-test-workbench/actions/workflows/ci.yml/badge.svg)](https://github.com/wangqiao258/ai-test-workbench/actions/workflows/ci.yml)

AI 机读取需求与接口、生成并执行用例、回写分析；平台保存资产索引、运行证据并完成人工评审，不克隆测试仓库、不执行测试。被测系统由 AI 机访问。

## 快速开始

### 后端

```bash
cd backend
python -m venv .venv
pip install -e ".[dev]"
cp .env.example .env   # Windows 用 copy；修改 DATABASE_URL、JWT_SECRET
alembic upgrade head
uvicorn app.main:app --reload --port 8000
```

初始化账号与项目：

```bash
python -m scripts.manage create-user --username tester --name 你的名字
python -m scripts.manage create-project --name 商城接口 --entry 商城前端=http://127.0.0.1:8080
python -m scripts.manage add-member --project 商城接口 --username tester --role admin
```

### 前端

```bash
cd frontend
npm install
npm run dev
```

打开 http://127.0.0.1:5173，`/api` 与 `/ingest` 已代理到 `http://127.0.0.1:8000`。

## AI 接入

- 用例正文先 push 到 `project.testRepo`，再调 `POST /ingest/v1/catalog` 上报索引；接入顺序为 `GET /ingest/v1/whoami` → catalog → run → analysis，批量写入带 `Idempotency-Key`。
- `evidence` / `exchange_index` 必须属于当前 run_case；首选随 run 上传 `cases[].exchanges`（由测试脚本生成，headers/body 原样上传、不脱敏；超过 64KB 的 body 自动落附件），`contract / regression / spec-mismatch` 类 finding 未带证据且该用例无 exchanges/HAR 时返回 422。HAR 仅作可选排障附件：需要时先传不含 analysis 的 run，等 `GET /ingest/v1/jobs/{job_id}` 成功后再回写 analysis。
- 同一缺陷跨轮复现时，`regression / duplicate` 必须带 `related_finding_id`（首次发现的 external_id）；平台把它挂到原 finding 作为回归证据，不生成新的待评审项。回归 finding 只需 `external_id / nodeid / related_finding_id / 证据`，其余文本字段可省略并继承根 finding。
- finding 建议带 `expected` / `actual`（预期与实际结果）；评审页会把它们与 `summary / root_cause / impact` 一起排成缺陷报告，缺省时回退到根 finding。
- 用例入库时平台按 `name + tags` 计算 `fingerprint`；生成前先批量 `mode=claim`，`reuse` 时复用 `existing_nodeid`，`match=batch` 表示同批内重复；catalog 返回 `duplicates` 时同样复用。`/requirements/{id}/associations` 会返回已有用例名册（cases），生成前先读可避免重复。
- 发现 / 缺陷详情支持 `view=brief`：去掉可再取的重复证据（occurrences、日志、契约全文等），保留判定字段；默认 `view=full`。列表同样可用 `view=brief` 做批量初筛。
- 项目 Token 调用 `/ingest/v1/*`；页面「复制给 AI」生成只读票据，默认 60 分钟，只绑定当前 finding / defect。
- 协议详情：`/ingest/docs`、`/ingest/openapi.json`（仅 ingest）、`/openapi.json`（全量）。

## 配置与校验

- 配置见 `backend/.env.example`：`DATABASE_URL`、`JWT_SECRET`、`SECRETS_KEY`、`AI_TICKET_TTL_MINUTES`。
- 本地校验：`cd backend && ruff check . && pytest`；`cd frontend && npm run build`。CI 在 PostgreSQL 15 上从零执行 `alembic upgrade head`。
- 改代码前先读 `AGENTS.md`：一页纸写清两道门禁的命令、五条分层禁令、撞到门禁时的正确做法。细则见 `docs/arch-gate.md`、`docs/size-gate.md`。外部贡献流程见 `CONTRIBUTING.md`。
- 合并到 `main` 后自动打 tag；部署时写入 `version.env`，通过 `APP_VERSION` 注入前后端。请求响应 body、HAR 和截图保存在 `backend/storage/`。

## 环境要求

Python >= 3.11，Node.js >= 18，PostgreSQL 15。

## License

[MIT](LICENSE)
