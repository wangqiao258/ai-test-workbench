# 减法门禁（size-gate）

> 目标：让代码体量与功能面**只允许下降**。做减法时用它兜底。

## 为什么需要它

arch-gate 保证结构正确，但不阻止代码越长越多。这个门禁反过来：
新增代码、新增端点、新增文件一律失败；删代码永远放行。

## 预算项

| 规则 | 含义 | 方向 |
|---|---|---|
| SIZE001 | backend/app 生产代码行数 | 只降 |
| SIZE002 | backend/app 生产代码文件数 | 只降 |
| SIZE003 | frontend/src 代码行数（.ts/.tsx，**Prettier 格式化后**） | 只降 |
| SIZE004 | frontend/src 样式行数（.css） | 只降 |
| SIZE005 | /api/v1 端点数量 | 只降 |
| SIZE006 | /ingest/v1 端点数量 | 只降 |
| SIZE007 | backend/app 模块级公开函数数量 | 只降 |
| SIZE008 | 测试文件数量 | **只升** |
| SIZE009 | 测试函数数量 | **只升** |
| SIZE010 | 新增端点前端无人调用 | 拦截 |
| SIZE011 | 允许清单条目已失效 | 拦截 |
| SIZE012 | backend/scripts 代码行数 | 只降 |
| SIZE014 | 预算文件缺失或缺少必需项 | 拦截 |
| SIZE015 | 预算文件被手工修改（指纹不匹配） | 拦截 |
| SIZE016 | 格式化后仍有超长行（> 160 字符） | 拦截 |
| SIZE017 | 前端格式化统计本身跑不起来 | 拦截 |

## 当前预算（基线，2026-12-04）

| 项 | 值 |
|---|---|
| backend/app 行数 | 8794 |
| backend/app 文件数 | 87 |
| frontend/src 格式化后行数 | 9197 |
| frontend/src 样式行数 | 4983 |
| /api/v1 端点 | 47 |
| /ingest/v1 端点 | 26 |
| 公开函数 | 195 |
| backend/scripts 行数 | 250 |
| 测试文件 | 25 |
| 测试函数 | 123 |

## 四个容易被绕过的点，已经堵住

**1. 删测试换减量**
如果只统计生产代码，删测试就能让指标变好看。所以 SIZE008/SIZE009 方向相反：删一个测试立刻失败。

**2. 调大预算**
`--update-budget` 检测到任何预算项被调大就返回 1，且**不修改文件**。只能收紧，不能放宽。
`size_budget.json` 与同名 `.lock` 指纹绑定；手改数字会触发 SIZE015，`--update-budget` 会同步刷新指纹。

**3. 新增没人用的功能**
SIZE010 要求每个新端点在前端有对应调用。若确实供外部/AI 调用，加进 `size_budget.json` 的 `unused_endpoints`；条目失效会报 SIZE011，避免清单腐烂。

**4. 把代码压成一行**
原始行数可以被压行抹平。SIZE003 改成统计格式化后行数，并配 SIZE016 拦超长行，
详见下面两节。存量压缩行已经清掉，只有 SVG 路径数据这类无法折行的例外。

## 为什么统计"格式化后"的行数

按原始行数统计，把 30 行 JSX 压成 1 行就能让 SIZE003 变好看，减法门禁反而奖励
不可读的代码。所以 SIZE003 的量法改成：**先用 Prettier 按仓库配置格式化，再数行**。
压行不再影响指标，删代码才是唯一让数字下降的方式。

实现分两半：

- `frontend/scripts/measure-formatted-loc.mjs`：从 stdin 读文件清单，逐个
  `prettier.format()`，返回 `{path, loc, longLines}`。
- `size_rules.py`：通过 stdin/stdout 调用它，累加 `loc`、收集 `longLines`。

两侧都**失败关闭**：找不到 node、脚本缺失、脚本非零退出、返回结构不对，一律报
SIZE017 并让 CI 红。不存在"格式化失败就退回原始行数"的降级路径——那等于把这条
规则关掉。

因此 `size-gate` 工作流必须先装前端依赖再跑校验（Prettier 是 devDependency）：

```yaml
- uses: actions/setup-node@v7
  with: { node-version: "22", cache: npm, cache-dependency-path: frontend/package-lock.json }
- name: 安装前端依赖
  working-directory: frontend
  run: npm ci
```

`frontend/package.json` 与 `package-lock.json` 必须同步，否则 `npm ci` 直接 EUSAGE
退出，门禁在第一步就红。加 prettier 这类工具依赖时记得一起提交 lock 变更。

## 超长行检查（SIZE016）

格式化之后仍然超过 **160 字符**的行会被拦下。这是配套约束：格式化统计让"压行"
失去了收益，但压行本身仍然是坏代码，需要显式禁止。上限取 160 而不是 Prettier 的
`printWidth: 120` 是留余量——长字符串、长属性值确实无法折行。

两处例外，在脚本内判断：

- `<path d="..." />` 这类 SVG 图标路径数据（拆开会变形，Prettier 也会合回去）
- 含 `data:image/svg+xml` 的内联 data URI

上限只在 `size_rules.py` 里定义一次，以参数形式传给 node 脚本，避免两边常量漂移。

## 怎么做减法

```bash
# 1. 删代码 / 删功能
# 2. 收紧预算（这一步必须做，否则预算虚高）
cd backend
python tests/architecture/size_rules.py --root . --budget size_budget.json --update-budget
# 3. 提交
```

CI 在体量下降时会在日志里列出"哪些预算项可以收紧"。

## 当前已确认的死端点

当前无登记项。`GET /projects/{id}/audit`、`GET /projects/{id}/summary` 与 `GET /projects/{id}/findings/{fid}` 已删除，相关 service/schema 一并移除。后续若再发现死端点，仍按 `unused_endpoints` 流程登记和删除。

## 改前端取数方式时

`size_rules.py` 用正则识别前端取数调用：

```python
_CALL_RE = re.compile(
    r"(?:request|fetchJson|fetchAllPages|download)\s*(?:<[^()]*>)?\s*\(\s*[`'\"]([^`'\"]+)[`'\"]"
)
```

新增别的取数封装（如 `fetchStream`）要同步加进这个正则，否则会把在用的端点误报成"无人调用"。

## 自检

门禁自身有 31 个自检用例（含超长行拦截、格式化失败 SIZE017 两条），CI 里先跑自检再跑校验：

```bash
cd backend
python tests/architecture/size_selftest.py
```

自检保持零依赖：内存夹具用原始行数，真实 CLI 端到端用例显式传 `--raw-frontend-loc`，
Prettier 集成由 size-gate 的正式校验覆盖。
