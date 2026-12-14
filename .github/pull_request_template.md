## 这个 PR 做了什么

<!-- 一句话说清意图，不要复述 diff -->

## 新增的每段代码，被谁引用

<!--
必答。答不上来的，这次就该删掉而不是合入。
三类都算合格答案：
- 业务路径：`XxxView` → `POST /api/v1/...` → `services/xxx.py:func`
- 外部契约：AI agent / 第三方按 `docs/size-gate.md` 的 ingest 协议调用
- 测试入口：只被测试使用（请在下面说明为什么不能合进现有测试）
-->

## 删除了什么

<!-- 删掉的功能、端点、文件；没有就写"无"。
     减法门禁只奖励"删掉真正没用的东西"，不奖励删注释和空行。 -->

## 门禁

- [ ] 本地已跑：`ruff check backend`、`pytest`、`npm run build`
- [ ] `size_rules.py` 通过（坏东西没有增加）
- [ ] `arch_rules.py` 通过
- [ ] 若 `size_budget.json` 的计数被调大：已用 `--update-budget --reason` 生成
      （`Budget Audit` 会把理由留痕在 job summary；没理由的调大工具会直接拒绝）
- [ ] 若新增了公开函数/模块：确认有真实引用方，没有 dead code 遗留
