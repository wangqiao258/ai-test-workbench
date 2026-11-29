# 架构门禁（arch-gate）

## 它解决什么

这个项目的模块化是**靠作者自觉维持**的，不是靠机制保障的。已知的三类问题：

1. `api/v1/projects.py` 横向 `from app.api.v1.runs import run_out`（路由互依赖）
2. `api/v1/` 与 `api/ingest/` 的 `_load_finding` / `_load_defect` / 列表组装**逐行重复**
3. `services/` 沦为杂物层：19 个文件里 6 个不足 1.3KB

单靠 code review 拦不住，因为**假修复看起来像真修复**。

## 假修复为什么过不了

| 假修复手法 | 检测结果 |
|---|---|
| 改函数名 | AST 归一化抹掉标识符，指纹不变 → 计数不降 |
| 改局部变量名 | 同上 → 计数不降 |
| 把重复代码挪到第三个文件 | 参与重复的函数数**增加** → 更糟 |
| `# arch: ignore` 批量消音 | 缺 `reason=` / `until=` 直接报错；有到期日，过期即失败 |
| 调大 `arch_baseline.json` | `--update-baseline` 直接拒绝写入并返回 1 |

## 规则表

| 规则 | 含义 |
|---|---|
| ARCH001 | api 层横向 import 其它 api 模块 |
| ARCH002 | services 反向 import api |
| ARCH003 | core 依赖外层 |
| ARCH004 | db 依赖外层 |
| ARCH005 | 跨文件精确重复代码 |
| ARCH006 | 结构性重复（改名即可绕过的那类） |
| ARCH007 | 路由函数承担查询编排（>4 次查询调用） |
| ARCH008 | service 模块退化为单函数仓储包装（<=40 行且 <=1 个公开函数） |
| ARCH009 | 前后端契约字段漂移 |
| ARCH901 | 抑制注释无理由 / 无到期日 / 已过期 |
| ARCH902 | 相对 import 无法解析（层级越界） |

> 历史规则 `ARCH900`（基线被调大）已删除：它从未有过任何 `report.add` 调用，
> 属"声明了但没实现"。其真实语义已被 `ARCH014` 覆盖 —— 手改基线数字被 sha256
> 指纹锁拒绝，删规则键被缺键检查拒绝，`--update-baseline` 调大被写入前比对拒绝。
> 保留一个永远为 0 的规则只会制造"棘轮自检正常"的错觉。

## 零容忍模式（当前配置）

`arch_baseline.json` 全部为 **0**。含义：

- **任何一条架构违规都会让 CI 立即失败**，没有存量豁免
- 修好之后无需改基线（它已经是 0，没有下调空间）
- `--update-baseline` 已禁用调大：只要检测到任何规则数量上升，直接拒绝写入并返回 1

也就是说，想让 CI 变绿，**只能真的把代码改对**，不存在"改个数字"的捷径。

> 历史遗留的"待修 34 处存量"已全部修复，基线现为全 0。如果你看到本文档的旧版本
> 提到 ARCH001=2 / ARCH005=10 之类的存量，那是修复前的状态，已过期。

## 相对 import

`from ..api.v1.projects import x` 这类写法会被解析成绝对模块名后再做层级判定，
与 `from app.api.v1.projects import x` 得到完全相同的结论。写成相对 import
不能绕过 ARCH001-004。层级越界（超出仓库根）会报 **ARCH902**。


## 失败必须是"判定"，不是"崩溃"

门禁的每一种失败都走显式判定（打印 `ARCH014` 之类的规则号后返回 1），
**不允许靠未处理异常（traceback）退出**。

区别很关键：退出码都是 1，但

- **判定失败** = "基线不可信，我拒绝放行" —— 意图明确，加日志/告警都接得住
- **崩溃失败** = "我出 bug 了" —— 一旦有人给 `main` 加宽异常处理，崩溃消失、
  门禁同时失效，而 CI 依然全绿

真实踩过：`check_lock` 里 `baseline_digest(path)` 对不存在的文件抛
`FileNotFoundError`，绕过 `except BaselineError` 变成 traceback。当时 CI 上
"基线缺失"看起来被拦住了，实际是靠崩溃拦的。

对应自检断言（`selftest.py` / `size_selftest.py` 里的 `*_is_clean_failure`）：

```python
assert rc != 0                      # 确实失败了
assert "Traceback" not in out       # 但不是崩溃
assert "ARCH014" in out             # 而是走了判定路径
```

第三条是关键：只断言"非零退出"会放过崩溃式失效。

## 临时抑制

```python
def legacy_thing():  # arch: ignore rule=ARCH001 reason=等 v0.3 合并路由 until=2027-03-01
    ...
```

三个字段缺一不可，且 `until` 过期后 CI 会失败。

注意：抑制注释会让 ARCH901 计数上升，零容忍模式下同样会导致 CI 失败。零容忍模式与抑制机制互斥 —— 如需抑制，必须同时调整基线，这相当于一次显式的、可审计的决策。
