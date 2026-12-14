# 减法门禁（size-gate）

> 目标：只让"坏东西"变少。**不统计总行数。**

## 为什么不再卡总行数

旧版把 `backend/app` 行数、`frontend/src` 行数、端点数、公开函数数都设成
"只降不升"的预算。这个设计有两个致命问题，实测都能看到：

1. **口径自带作弊路径。** 旧实现按 `splitlines()` 计数，含空行和注释。
   实测 `backend/app` 8666 行 = 代码 7447 + 空行 1183 + `#` 注释 36。
   也就是说"新增功能要删等量代码付费"在实操中的最优解是**删空行和注释**，
   凭空就有 1183 行额度。压行数不是副作用，是这套规则的理性反应。
2. **数字会被第三方改动。** 前端口径是 Prettier 格式化后的行数，格式化器
   版本一变，同一份源码的行数就变。依赖升级会无端消耗代码额度，
   dependabot 的 PR 已经撞过这类红灯。

根因是范畴错误：**行数随产品增长**，而"只降不升"适合的是**真值恒为 0** 的量。
所以现在只盯后者——合法开发不会让它们增加，而 AI 留下的垃圾一定会。

## 规则表

| 规则 | 指标 | 方向 |
|---|---|---|
| SIZE020 | 超过单文件行数上限的文件数 | 只降 |
| SIZE021 | 超过单函数语句上限的函数数 | 只降 |
| SIZE022 | 未被任何模块引用的公开导出数 | 只降 |
| SIZE023 | 没有任何模块 import 的非入口模块数（孤儿文件） | 只降 |
| SIZE024 | 超过行宽上限的源码行数 | 只降 |
| SIZE010 | `/api/v1` 端点前端无人调用 | 只降 |
| SIZE008 | 测试文件数 | **只升** |
| SIZE009 | 测试函数数 | **只升** |
| SIZE011 | 允许清单条目已失效 | 拦截 |
| SIZE014 | 预算文件缺失 / 缺项 / schema 版本不符 | 拦截 |
| SIZE015 | 预算文件被手工修改（指纹不匹配） | 拦截 |
| SIZE017 | 统计本身跑不起来 | 拦截 |

`SIZE001-007`、`SIZE012`、`SIZE016` 已退役（都是总行数/总数口径）。

## 阈值写在代码里，基线写在 JSON 里

这是本门禁最重要的一条设计：

| | 放在哪 | 怎么改 |
|---|---|---|
| 阈值（600 行/文件、60 语句/函数、160 字符/行） | `size_rules.py` 的 `CAPS` | 改代码，走 CODEOWNERS 评审 |
| 基线（当前有多少个坏东西） | `size_budget.json` 的 `counts` | `--update-budget`，带指纹锁 |

分开的原因：**调大阈值和手改基线是两条不同的绕过路径**。阈值放在数据文件里，
改一个数字就能让对应计数静默清零；放在代码里，它必然出现在 diff 上。

当前阈值：`file_lines_py=600`、`file_lines_ts=800`、`file_lines_css=900`、
`function_statements=60`、`line_length=160`。按实测最大值留约 10% 余量
（最大 py 文件 578 行、最大 tsx 769 行；最大函数 77 条语句）。

CSS 阈值是 900，而 `run-views.css` 有 1779 行：它是存量债务，`files_over_cap`
基线记了 2（`run-views.css`、`assets-cases.css`），只允许往下走。阈值不为迁就
存量而抬高，否则永远没有拆分的动力。

## 基线变更的三种情形

```bash
# 1. 坏东西变少了 —— 正常重构，直接收紧
python backend/tests/architecture/size_rules.py --root . \
  --budget backend/size_budget.json --update-budget

# 2. 坏东西变多了 —— 必须给理由，并过 code owner 审批
python backend/tests/architecture/size_rules.py --root . \
  --budget backend/size_budget.json --update-budget \
  --reason "PR #123 引入外部调用方，评审已批"

# 3. 直接手改 JSON —— 指纹锁拦下（SIZE015）
```

情形 2 不再被工具硬拒绝。旧版硬拒绝的结果是"合法功能只能靠删等量代码付费"，
压力最终转移到压缩可读性上；现在改成由人决定，但要求留痕：

- `exceptions` 里会写入 `{rule, metric, before, after, reason, at}`
- `Budget Audit`（job 名「基线变更留痕」）对比 base 分支，把调大项和理由写进
  job summary，PR 页面可见
- 没有 `exceptions` 记录的调大会被标成"疑似绕过 `--update-budget`"，但**不阻断**

**为什么这里不是审批：** 本仓库目前是单人推送，而 GitHub 不承认 PR 作者的自我
批准。`Require review from Code Owners` 在这种仓库里等于永久红——只能管理员强制
合并，规则也就不存在了。所以这一层降级为留痕；等有了第二个可审批的身份，把
`scripts/ci/budget_audit.py` 的 `--mode` 改成 `enforce`（workflow 里对应一行），
再开分支保护，就能恢复成真正的阻断。

指纹锁与留痕是两道不同的防线：留痕让放宽可见、可追溯；指纹锁防绕过流程直接
改数字。真正的主门禁仍是"坏东西计数不得超过基线"。

## v1 → v2 迁移

v1 文件（含 `budget` 字段）会被判 `SIZE014 schema 版本不符`。迁移只需一次：

```bash
python backend/tests/architecture/size_rules.py --root . \
  --budget backend/size_budget.json --update-budget
```

迁移时所有计数项都是"新增项"，不会被当成放宽。旧 `budget` 字段随写入消失。

## 与 arch-gate 的分工

| | arch-gate | size-gate |
|---|---|---|
| 管什么 | 结构是否正确 | 熵是否在减少 |
| 规则 | 分层依赖、契约漂移、跨文件重复指纹 | 未使用导出、孤儿文件、超限、未调用端点 |
| 基线 | `arch_baseline.json`（全 0，零容忍） | `size_budget.json`（存量债务，只降） |

**重复代码只在 arch-gate 里管**（ARCH005/006，全仓唯一 AST 归一化指纹）。
不要再加一个"重复率上限"：给了 5% 额度就等于给了合法副本额度，
比现在的零容忍更松，而且会让同一个指标有两个 owner。

## 本地与 CI 同构

门禁全部基于 Python 标准库（AST + 文本统计），不需要 node、不需要 `npm ci`：

| 位置 | 跑什么 | 耗时 |
|---|---|---|
| pre-commit | `size_rules.py` 判定 | ~1.5s |
| CI | `size_selftest.py` 自检 + 判定 | ~9s |

自检只在 CI 跑：它含 39 条用例并逐个起子进程，本地每次提交都跑太慢。
需要本地验证门禁本身时手动执行 `python backend/tests/architecture/size_selftest.py`。

## 一套自检堵住的四个绕过点

| 绕过方式 | 堵法 |
|---|---|
| 删测试换减熵 | SIZE008/009 方向相反，删一个立刻失败 |
| 手改 JSON 数字 | `.lock` sha256 指纹（SIZE015） |
| `--update-budget` 无理由放宽 | 无 `--reason` 直接拒绝；有理由也要过审批 |
| 调大阈值让计数清零 | 阈值在代码里，改动必然进 diff，且受 CODEOWNERS 约束 |

## 长行检查（SIZE024）

超过 **160 字符**的行按"坏东西"计数，基线 0。两处例外，在代码里判断：

- `<path d="..." />` 这类 SVG 图标路径数据（拆开会变形）
- 含 `data:image/svg+xml` 的内联 data URI

旧实现要先用 Prettier 格式化再数行，因此必须装前端依赖。现在按原始文本数：
**行数已不是预算项，"压行"不再有收益**，所以不需要格式化来找回"真实行数"；
真正要挡的是"一行写 500 字符"这件事本身，原始文本直接就能看见。
这一改动顺带让门禁彻底不依赖 node——`npm ci` 装不上导致整块红灯的问题不再存在。

## 改前端取数方式时

`size_rules.py` 用一条不假设函数名的正则识别取数调用：

```python
_CALL_RE = re.compile(r"[\w$.]+\s*(?:<[^()]*>)?\s*\(\s*[`'\"](/[^`'\"]*)[`'\"]")
```

任何"第一个实参是以 `/` 开头的字符串字面量"的调用都算，`fetchStream('/x')`
这类新封装**不需要**同步改这里。旧实现硬编码了
`request|fetchJson|fetchAllPages|download` 四个名字，重构一层封装就会让全站
端点变成"无人调用"，逼人去加白名单，而白名单只许收缩——那是一条死路。

泛型里的尖括号允许嵌套（`[^()]*` 而不是 `[^<>()]*`）：`fetchJson<Page<X>>('/a')`
按"不许出现尖括号"写会整条漏匹配，端点被误判成无人调用。

## 已知边界（v1 口径，宁漏报不误报）

- **未使用导出**：同模块内的引用算"已使用"（基类、同文件辅助函数）。代价是
  "只被另一个死函数引用"的死代码会漏报。只查模块级 `def` / `class`，不查类方法。
- **孤儿文件**：只看 `backend/app`。前端模块暂未纳入，下一步用同一张图扩到
  `frontend/src`（入口 `main.tsx`、`vite-env.d.ts` 属例外）。
- **三个存量读数**：`unused_exports=3`、`files_over_cap=2`（两个 CSS 文件）、
  `functions_over_cap=1`（`services/ingestion.py:ingest_run`，77 条语句）。
  它们是基线而非豁免：只允许往下走。

## 怎么做减法

```bash
# 1. 删代码 / 拆超限文件 / 补引用
# 2. 收紧基线（这一步必须做，否则基线虚高，指标失去约束力）
python backend/tests/architecture/size_rules.py --root . \
  --budget backend/size_budget.json --update-budget
# 3. 提交
```

CI 在计数下降时会在日志里列出"哪些基线可以收紧"。
