# AI 协同测试工作台

[![CI](https://github.com/wangqiao258/ai-test-workbench/actions/workflows/ci.yml/badge.svg)](https://github.com/wangqiao258/ai-test-workbench/actions/workflows/ci.yml)

AI 机读取需求与接口、生成并执行用例、上传结果与证据；平台保存资产索引、运行证据并完成人工评审，不克隆测试仓库、不执行测试。被测系统由 AI 机访问。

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

- 接入入口：`/ingest/v1/*` 使用项目 Token（`X-Project-Token`）；先调 `GET /ingest/v1/whoami` 获取 `project`、`readiness`（含 `suggested`）、`workTicket`、`rules`、`actions`、`layers`、`secrets` 等，支持 `view=brief`、`steps=`、`sections=` 裁剪。只执行 scopes 覆盖的动作，路径以 `actions` 为准；字段级约束以 `/ingest/docs`、`/ingest/openapi.json` 与 `action.detail` 为准。
- 领取工单：`GET /ingest/v1/tickets/next` 一次只领一张「业务场景 × 验证手段」工单（含 `scenario`、`missingMethod`、`quota`、`variantHints`、`existingCases`、`runScope` 与租约）；204 表示没有缺口，必须停止；同一令牌已有工单时返回原单并续租。
- 局部读需求与接口：`requirement_detail` 按工单局部读需求（`mode=outline` 取 `#nodeKey`，`mode=section` 读所在章节）；已测接口优先复用，`find_operations` / `operation_detail` 按需查阅，`readiness.suggested` 含 `write_openapi` 时先调 `write_openapi` 导入 SUT 契约。
- 登记用例：用例正文先 commit 并 push 到 `project.testRepo`，再 `POST /ingest/v1/catalog` 上报索引（`mode=claim` 预检复用，`mode=catalog` 落库，`source` 须与项目测试仓库一致）；带 `ticketId` 时 `cases[].scenarios` 须声明工单的 `scenarioKey` / `method` / `variant`，平台绑定工单并写入 `runScope`。平台按 `name + tags` 计算 `fingerprint`，`reuse` 时复用 `existing_nodeid`。
- 执行与上传：平台不执行测试，AI 自行选择框架执行后 `POST /ingest/v1/runs` 上传（带 `ticketId`、`cases[].exchanges`）；失败用例必须带 `cases[].verification` 缺陷报告卡（`title / steps / actual / expected / severity`，`environment / analysis` 可选），否则验收不通过。可用 `read_run_case`、`read_exchange`、`read_run_stats` 核对结果与证据。
- 证据：优先随 run 上传 `cases[].exchanges`（原样上传、不脱敏；单条 body 超过 64KB 自动落附件）。HAR 仅作人工排障的可选附件：先传不含 exchanges 的 run，再按 `nodeid` 上传并轮询 `GET /ingest/v1/jobs/{job_id}`。
- 约束：批量写入带 `Idempotency-Key`，单次最多 50 条；`runs` 可传 `validate_only=true` 预检；测试凭据只引用名称，运行时注入环境变量。工单验收失败时 `runs` 返回 `ticketStatus=rework` 与 `reworkReasons`（如 `catalog_required`、`quota_not_met`、`defect_missing`、`defect_actual_mismatch`、`evidence_required`、`run_scope_mismatch` 等），不删除 run。
- 提示词分层：平台全局只维护「平台接入契约」（`core` 锁定，`guidance` 可按项目关闭或覆盖），项目规则只写本项目事实与偏好；whoami 的 `layers` 区分 platform / workflow / tools / project / scene。
- 页面「复制给 AI」生成只读票据，默认 60 分钟，只绑定单条 finding / defect。
- 协议详情：`/ingest/docs`、`/ingest/openapi.json`（仅 ingest）、`/openapi.json`（全量）。

## 配置与校验

- 配置见 `backend/.env.example`：`DATABASE_URL`、`JWT_SECRET`、`SECRETS_KEY`、`AI_TICKET_TTL_MINUTES`。
- 本地校验：`cd backend && ruff check . && pytest`；`cd frontend && npm run build`。CI 在 PostgreSQL 15 上从零执行 `alembic upgrade head`。
- 改代码前先读 `AGENTS.md`：一页纸写清两道门禁的命令、五条分层禁令、撞到门禁时的正确做法。细则见 `docs/arch-gate.md`、`docs/size-gate.md`。
- 合并到 `main` 后自动打 tag；部署时写入 `version.env`，通过 `APP_VERSION` 注入前后端。请求响应 body、HAR 和截图保存在 `backend/storage/`。

## 环境要求

Python >= 3.11，Node.js >= 18，PostgreSQL 15。

## License

[MIT](LICENSE)
