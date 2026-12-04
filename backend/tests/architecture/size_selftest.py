"""size_rules.py 的零依赖自检。

不装 pytest 也能跑。CI 里在正式校验之前执行，
保证"门禁自己没坏"——门禁静默失效比没有门禁更危险。
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
from pathlib import Path

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE))

import size_rules as size  # noqa: E402

# 自检保持零依赖：内存中的夹具用原始行数，真实 CLI 端到端用例也显式
# 传 --raw-frontend-loc。Prettier 集成由 size-gate 的正式校验覆盖。
_original_measure = size.measure


def _measure_without_formatter(root: Path, *, format_frontend: bool = True):
    return _original_measure(root, format_frontend=False)


size.measure = _measure_without_formatter

FAILED: list[str] = []
PASSED: list[str] = []
_CASE_SEQ = [0]


@contextlib.contextmanager
def local_env():
    """临时清掉 CI 标记，模拟开发者本地环境。

    size_rules 在 CI 环境下拒绝 --update-budget（防止洗预算）。但自检必须能
    测到 --update-budget 本身的行为，否则在 CI 里自检会被自己的保护逻辑挡住。
    """
    saved = {k: os.environ.pop(k) for k in ("CI", "GITHUB_ACTIONS") if k in os.environ}
    try:
        yield
    finally:
        os.environ.update(saved)


def write(root: Path, rel: str, content: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _fresh() -> Path:
    base = Path(tempfile.gettempdir()) / "size_gate_selftest"
    base.mkdir(parents=True, exist_ok=True)
    while True:
        _CASE_SEQ[0] += 1
        candidate = base / f"case{_CASE_SEQ[0]:03d}"
        if not candidate.exists():
            candidate.mkdir()
            return candidate


def make_repo(root: Path) -> Path:
    """一个最小可测仓库：2 个后端文件 + 1 个前端文件 + 1 个测试。"""
    write(
        root,
        "backend/app/api/v1/items.py",
        "from fastapi import APIRouter\n"
        "router = APIRouter(prefix='/projects')\n"
        "\n"
        "\n"
        "@router.get('/{pid}/items')\n"
        "def list_items(pid: str) -> dict:\n"
        "    return {'id': pid}\n"
        "\n"
        "\n"
        "@router.get('/{pid}/orphan')\n"
        "def orphan(pid: str) -> dict:\n"
        "    return {'id': pid}\n",
    )
    write(
        root,
        "backend/app/api/ingest/reads.py",
        "from fastapi import APIRouter\n"
        "router = APIRouter(prefix='/things')\n"
        "\n"
        "\n"
        "@router.get('/{tid}')\n"
        "def read_thing(tid: str) -> dict:\n"
        "    return {'id': tid}\n",
    )
    write(
        root,
        "backend/app/services/items.py",
        "def load_item(db, item_id):\n"
        "    return db.get(item_id)\n"
        "\n"
        "\n"
        "def list_items(db):\n"
        "    return []\n",
    )
    write(
        root,
        "frontend/src/services/api/items.ts",
        "import { fetchJson } from './client'\n"
        "\n"
        "export function listItems(pid: string) {\n"
        "  return fetchJson(`/projects/${pid}/items`)\n"
        "}\n",
    )
    write(
        root,
        "backend/tests/test_items.py",
        "def test_one() -> None:\n"
        "    assert True\n"
        "\n"
        "\n"
        "def test_two() -> None:\n"
        "    assert True\n",
    )
    write(
        root,
        "backend/scripts/manage.py",
        "def main() -> int:\n"
        "    return 0\n",
    )
    return root


# ---------------------------------------------------------------- 用例


def t_measure_counts() -> None:
    root = make_repo(_fresh())
    data = size.measure(root)
    m = data["metrics"]
    assert m["v1_endpoints"] == 2, f"v1 端点数应为 2，实得 {m['v1_endpoints']}"
    assert m["ingest_endpoints"] == 1, f"ingest 端点数应为 1，实得 {m['ingest_endpoints']}"
    # 公开函数：items 路由 2 个 + ingest 路由 1 个 + services 2 个 = 5
    assert m["public_functions"] == 5, f"公开函数应为 5，实得 {m['public_functions']}"
    assert m["test_files"] == 1, f"测试文件应为 1，实得 {m['test_files']}"
    assert m["test_functions"] == 2, f"测试函数应为 2，实得 {m['test_functions']}"
    assert "frontend_src_formatted_loc" in m, "前端预算项应使用格式化后行数"
    assert "frontend_src_loc" not in m, "旧原始行数预算项应移除，避免压行绕过"


def t_long_lines_reported() -> None:
    root = make_repo(_fresh())
    data = size.measure(root)
    data["frontend_long_lines"] = [
        {"path": "frontend/src/demo.ts", "line": 3, "length": 240, "text": "..."}
    ]
    limits = dict(data["metrics"])
    problems = size.compare_with_budget(data, {"budget": limits})
    assert any(p.rule == "SIZE016" for p in problems), "前端超长行未被拦截"


def t_metrics_failure_reports_size017() -> None:
    """格式化统计失败必须阻断，且要与超长行（SIZE016）区分开。

    两者处置方式不同：SIZE016 是"量出来了但超标"，SIZE017 是"根本没量出来"。
    合并成一个号会让 CI 里的人误以为只是格式问题。
    """
    root = make_repo(_fresh())
    budget = root / "size_budget.json"
    size.write_budget(
        budget,
        {
            "version": 1,
            "note": "test",
            "budget": size.measure(root)["metrics"],
            "unused_endpoints": [],
        },
    )

    def boom(*_args, **_kwargs):
        raise size.FrontendMetricsError("模拟格式化统计失败")

    saved = size.measure
    size.measure = boom
    try:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = size.main(["--root", str(root), "--budget", str(budget), "--json"])
    finally:
        size.measure = saved

    payload = json.loads(buf.getvalue())
    assert rc == 1, f"统计失败应返回 1，实得 {rc}"
    assert [p["rule"] for p in payload["problems"]] == ["SIZE017"], payload["problems"]


def t_endpoint_prefix_applied() -> None:
    root = make_repo(_fresh())
    eps = size.collect_endpoints(root / "backend", "app/api/v1")
    paths = {e.path for e in eps}
    assert "/projects/{pid}/items" in paths, f"router prefix 未拼接：{paths}"


def t_frontend_paths_normalized() -> None:
    root = make_repo(_fresh())
    used = size.frontend_paths(root / "frontend")
    assert "/projects/*/items" in used, f"模板串未归一化：{used}"


def t_unused_detected() -> None:
    root = make_repo(_fresh())
    data = size.measure(root)
    unused, _ = size.unused_endpoints(data, set())
    names = {e.func for e in unused}
    assert names == {"orphan"}, f"应只报 orphan，实得 {names}"


def t_allowlist_suppresses() -> None:
    root = make_repo(_fresh())
    data = size.measure(root)
    unused, stale = size.unused_endpoints(data, {"/projects/*/orphan"})
    assert not unused, f"允许清单未生效：{[e.func for e in unused]}"
    assert not stale, f"不应有失效条目：{stale}"


def t_stale_allowlist_reported() -> None:
    root = make_repo(_fresh())
    data = size.measure(root)
    _, stale = size.unused_endpoints(data, {"/projects/*/gone"})
    assert stale == ["/projects/*/gone"], f"失效条目未上报：{stale}"


def t_budget_blocks_growth() -> None:
    root = make_repo(_fresh())
    data = size.measure(root)
    tight = {k: v for k, v in data["metrics"].items()}
    tight["backend_app_loc"] = 1  # 故意设得很小
    problems = size.compare_with_budget(data, {"budget": tight})
    assert any(p.rule == "SIZE001" for p in problems), "体量超标未拦截"


def t_budget_allows_decrease() -> None:
    root = make_repo(_fresh())
    data = size.measure(root)
    # 测试项是"只允许增加"，所以放宽时不能动它们
    loose = {}
    for k, v in data["metrics"].items():
        loose[k] = v if k in size.MUST_NOT_DECREASE else v + 100
    problems = size.compare_with_budget(data, {"budget": loose})
    size_problems = [p for p in problems if p.rule.startswith("SIZE00")]
    assert not size_problems, f"删减被误拦：{size_problems}"


def t_test_deletion_blocked() -> None:
    """删测试不能算减量 —— 这是本门禁最容易被绕过的点。"""
    root = make_repo(_fresh())
    data = size.measure(root)
    limits = dict(data["metrics"])
    limits["test_files"] = 5  # 声称原本有 5 个
    problems = size.compare_with_budget(data, {"budget": limits})
    assert any(p.rule == "SIZE008" for p in problems), "删测试未被拦截"


def t_new_endpoint_blocked() -> None:
    root = make_repo(_fresh())
    data = size.measure(root)
    limits = dict(data["metrics"])
    limits["v1_endpoints"] = 1  # 声称原本只有 1 个
    problems = size.compare_with_budget(data, {"budget": limits})
    assert any(p.rule == "SIZE005" for p in problems), "新增端点未被拦截"


def t_update_budget_rejects_growth() -> None:
    root = make_repo(_fresh())
    budget = root / "size_budget.json"
    budget.write_text(
        json.dumps({"budget": {k: 0 for k in size.BUDGET_KEYS}}), encoding="utf-8"
    )
    before = budget.read_text(encoding="utf-8")
    with local_env():
        rc = size.main(["--root", str(root), "--budget", str(budget), "--update-budget"])
    assert rc == 1, f"调大预算应返回 1，实得 {rc}"
    assert budget.read_text(encoding="utf-8") == before, "被拒绝时不应改写预算文件"


def t_update_budget_allows_shrink() -> None:
    root = make_repo(_fresh())
    budget = root / "size_budget.json"
    # 宽松预算：生产项给大值，测试项给小值（测试只允许增加，小值代表"可以增长"）
    generous = {}
    for k in size.BUDGET_KEYS:
        generous[k] = 1 if k in size.MUST_NOT_DECREASE else 9999
    budget.write_text(json.dumps({"budget": generous}), encoding="utf-8")
    with local_env():
        rc = size.main(["--root", str(root), "--budget", str(budget), "--update-budget"])
    assert rc == 0, f"收紧预算应成功，实得 {rc}"
    after = json.loads(budget.read_text(encoding="utf-8"))
    assert after["budget"]["v1_endpoints"] == 2, "预算未按实测收紧"


def t_first_time_update_works() -> None:
    """首次接入时预算文件不存在，不能被"只许下调"挡住。"""
    root = make_repo(_fresh())
    budget = root / "size_budget.json"
    assert not budget.exists()
    with local_env():
        rc = size.main(["--root", str(root), "--budget", str(budget), "--update-budget"])
    assert rc == 0, f"首次生成预算应成功，实得 {rc}"
    assert budget.is_file(), "预算文件未生成"


def t_scripts_counted() -> None:
    """scripts/ 也属生产代码。

    只统计 backend/app 会留下绕过口子：在 scripts/ 里加功能不会触发任何预算项。
    实测在真实仓库中发生过（新增 258 行 manage.py 而门禁全绿）。
    """
    root = make_repo(_fresh())
    m = size.measure(root)["metrics"]
    # manage.py: "def main() -> int:" + "    return 0" = 2 行
    assert m["backend_scripts_loc"] == 2, f"scripts 行数应为 2，实得 {m['backend_scripts_loc']}"


def t_scripts_growth_blocked() -> None:
    root = make_repo(_fresh())
    data = size.measure(root)
    limits = dict(data["metrics"])
    limits["backend_scripts_loc"] = 0
    problems = size.compare_with_budget(data, {"budget": limits})
    assert any(p.rule == "SIZE012" for p in problems), "scripts 增长未被拦截"


def t_app_growth_blocked() -> None:
    root = make_repo(_fresh())
    data = size.measure(root)
    limits = dict(data["metrics"])
    limits["backend_app_loc"] = 0
    problems = size.compare_with_budget(data, {"budget": limits})
    assert any(p.rule == "SIZE001" for p in problems), "app 增长未被拦截"


def t_missing_budget_key_blocked() -> None:
    """删掉预算文件里的某个键 = 放弃该项约束，必须报错。"""
    root = make_repo(_fresh())
    data = size.measure(root)
    limits = dict(data["metrics"])
    limits.pop("backend_app_loc")
    problems = size.compare_with_budget(data, {"budget": limits})
    assert any(p.rule == "SIZE014" for p in problems), "缺失预算项未被拦截"


def t_missing_budget_file_blocked() -> None:
    root = make_repo(_fresh())
    data = size.measure(root)
    problems = size.compare_with_budget(data, {})
    assert any(p.rule == "SIZE014" for p in problems), "预算文件缺失未被拦截"


def t_new_budget_key_allowed() -> None:
    """门禁升级新增预算项时，不应被"只许下调"挡住。"""
    root = make_repo(_fresh())
    budget = root / "size_budget.json"
    metrics = size.measure(root)["metrics"]
    old = {k: v for k, v in metrics.items() if k != "backend_scripts_loc"}
    budget.write_text(json.dumps({"budget": old}), encoding="utf-8")
    with local_env():
        rc = size.main(["--root", str(root), "--budget", str(budget), "--update-budget"])
    assert rc == 0, f"补齐新增预算项应成功，实得 {rc}"
    after = json.loads(budget.read_text(encoding="utf-8"))
    assert "backend_scripts_loc" in after["budget"], "新增项未写入"


def t_json_output_is_parseable() -> None:
    root = make_repo(_fresh())
    budget = root / "size_budget.json"
    with local_env():
        size.main(["--root", str(root), "--budget", str(budget), "--update-budget"])

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        size.main(["--root", str(root), "--budget", str(budget), "--json"])
    payload = json.loads(buf.getvalue())
    assert "metrics" in payload and "problems" in payload, "JSON 结构不完整"


# ---------------------------------------------------------------- fail-closed 端到端
#
# 上面的用例多数直接调内部函数，测的是"判定逻辑对不对"。
# 但门禁最危险的失效是**保护机制被改回旧行为**，而判定逻辑完全不变：
#   CI 里允许 --update-budget、allowlist 允许调大、async 函数不计数 ——
# 这些都不会让任何函数级用例变红，CI 却已经形同虚设。
#
# 这一组用子进程跑真实 CLI，断言退出码。GitHub 是唯一检测源，
# 只有退出码级别的断言才能证明"门禁不会静默放行"。

_SIZE_PY = _HERE / "size_rules.py"


def _run_cli(root: Path, *args: str, ci: bool = True) -> tuple[int, str]:
    import subprocess

    env = dict(os.environ)
    if ci:
        env["CI"] = "true"
        env["GITHUB_ACTIONS"] = "true"
    else:
        env.pop("CI", None)
        env.pop("GITHUB_ACTIONS", None)
    proc = subprocess.run(
        [sys.executable, str(_SIZE_PY), "--raw-frontend-loc", *args],
        cwd=str(root),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )
    return proc.returncode, proc.stdout + proc.stderr


def _budget_repo() -> Path:
    """干净的最小仓库 + 与实测一致的预算文件。"""
    root = make_repo(_fresh())
    budget = root / "size_budget.json"
    data = size.measure(root)
    metrics = data["metrics"]
    # make_repo 的夹具里有一个前端未引用的端点，属 SIZE010 告警项，
    # 必须进白名单否则干净仓库也会红。第一个返回值才是"未调用端点"。
    unused, _stale = size.unused_endpoints(data, set())
    allow = sorted({size.normalize_path(ep.path) for ep in unused})
    payload = {
        "version": 1,
        "note": "test",
        "budget": metrics,
        "unused_endpoints": allow,
    }
    size.write_budget(budget, payload)
    return root


def t_cli_budget_clean_passes() -> None:
    """预算与实测一致时应放行。对照组。"""
    root = _budget_repo()
    rc, out = _run_cli(root, "--root", ".", "--budget", "size_budget.json")
    assert rc == 0, f"干净仓库应 rc=0，实得 {rc}\n{out}"


def t_cli_update_budget_refused_in_ci() -> None:
    """CI 里 --update-budget 必须被拒绝。

    否则"删掉 size_budget.json 再 --update-budget"就能把任意体量洗白
    （旧预算为空 -> 无对比基准 -> 直接写入新数字）。
    """
    root = _budget_repo()
    (root / "size_budget.json").unlink()
    rc, out = _run_cli(root, "--root", ".", "--budget", "size_budget.json", "--update-budget")
    assert rc != 0, f"CI 中删预算+update-budget 应失败，实得 rc={rc}\n{out}"
    assert "CI" in out, f"报错应提到 CI 限制\n{out}"
    assert not (root / "size_budget.json").is_file(), "CI 中不应生成预算文件"


def t_cli_budget_growth_fails() -> None:
    """体量超预算必须失败。"""
    root = _budget_repo()
    path = root / "size_budget.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["budget"]["backend_app_loc"] = 0
    size.write_budget(path, data)
    rc, out = _run_cli(root, "--root", ".", "--budget", "size_budget.json")
    assert rc != 0, f"超预算应失败，实得 rc={rc}\n{out}"
    assert "SIZE001" in out, f"应报 SIZE001\n{out}"


def t_lock_detects_hand_edit() -> None:
    """手改预算数字必须被指纹拦下，不能只靠自觉。"""
    root = _budget_repo()
    path = root / "size_budget.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["budget"]["backend_app_loc"] = 999999
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    rc, out = _run_cli(root, "--root", ".", "--budget", "size_budget.json")
    assert rc != 0, f"手改预算应失败，实得 rc={rc}\n{out}"
    assert "SIZE015" in out, f"应报 SIZE015\n{out}"


def t_async_test_counted() -> None:
    """`async def test_` 必须计入测试函数数。

    原实现只匹配 `def test_`，把测试改成 async 就能让"测试只允许增加"
    这条约束失效（数字变小反而合规）。
    """
    root = make_repo(_fresh())
    write(
        root,
        "backend/tests/test_async_case.py",
        """
        async def test_alpha():
            assert True


        async def test_beta():
            assert True
        """,
    )
    m = size.measure(root)["metrics"]
    # make_repo 里已有 1 个 def test_，加上 2 个 async def test_ = 3
    assert m["test_functions"] >= 3, f"async def test_ 未被计数，实得 {m['test_functions']}"


def t_async_test_removal_blocked() -> None:
    """删掉 async 测试必须触发"测试只允许增加"。

    这是上一个用例的端到端版本：直接验证门禁退出码。
    """
    root = _budget_repo()
    budget = root / "size_budget.json"
    data = json.loads(budget.read_text(encoding="utf-8"))
    data["budget"]["test_functions"] = 5
    size.write_budget(budget, data)
    rc, out = _run_cli(root, "--root", ".", "--budget", "size_budget.json")
    assert rc != 0, f"测试数低于预算应失败，实得 rc={rc}\n{out}"
    assert "SIZE009" in out, f"应报 SIZE009\n{out}"


def t_allowlist_cannot_grow() -> None:
    """--update-budget 不得把未调用端点白名单调大。

    白名单是"允许存在但不告警"的端点集合，调大它等于一次操作吞掉
    全部 SIZE010 告警。只允许收缩。
    """
    root = make_repo(_fresh())
    budget = root / "size_budget.json"
    metrics = size.measure(root)["metrics"]
    # 白名单里放一个不存在的端点，收缩逻辑会把它剔除
    payload = {
        "version": 1,
        "note": "test",
        "budget": metrics,
        "unused_endpoints": ["/api/v1/stale-endpoint-that-no-longer-exists"],
    }
    budget.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with local_env():
        rc = size.main(["--root", str(root), "--budget", str(budget), "--update-budget"])
    assert rc == 0, f"收紧白名单应成功，实得 rc={rc}"
    after = json.loads(budget.read_text(encoding="utf-8"))
    assert after["unused_endpoints"] == [], (
        f"过期的白名单项应被剔除，实得 {after['unused_endpoints']}"
    )


def t_cli_missing_budget_is_clean_failure() -> None:
    """预算缺失必须是**判定失败**，不能是未处理异常。

    和 arch 侧 check_lock 的坑同源：load_budget 对缺失/损坏都返回 {}，
    必须由 compare_with_budget 报 SIZE014 拦下。如果哪天改成在 load 里
    直接 read_text，就会变成 FileNotFoundError 崩溃 —— 退出码仍是 1，
    但那是"程序崩了"不是"判定不可信"，加宽异常处理就会同时失效。
    """
    root = _budget_repo()
    (root / "size_budget.json").unlink()
    rc, out = _run_cli(root, "--root", ".", "--budget", "size_budget.json")
    assert rc != 0, f"预算缺失应失败，实得 rc={rc}\n{out}"
    assert "Traceback" not in out, f"不应出现未处理异常\n{out}"
    assert "SIZE014" in out, f"应走 SIZE014 判定路径，而非崩溃\n{out}"


def t_cli_corrupt_budget_is_clean_failure() -> None:
    """预算文件损坏（非法 JSON）也必须干净失败，不能崩溃。"""
    root = _budget_repo()
    (root / "size_budget.json").write_text("{ not valid json", encoding="utf-8")
    rc, out = _run_cli(root, "--root", ".", "--budget", "size_budget.json")
    assert rc != 0, f"预算损坏应失败，实得 rc={rc}\n{out}"
    assert "Traceback" not in out, f"不应出现未处理异常\n{out}"
    assert "SIZE014" in out, f"应走 SIZE014 判定路径，而非崩溃\n{out}"


# ---------------------------------------------------------------- 运行


def check(name: str, fn) -> None:
    try:
        fn()
    except AssertionError as exc:
        FAILED.append(f"{name}: {exc}")
    except Exception as exc:  # noqa: BLE001
        import traceback

        FAILED.append(f"{name}: {type(exc).__name__}: {exc}\n{traceback.format_exc()}")
    else:
        PASSED.append(name)


def _cleanup() -> None:
    import shutil

    base = Path(tempfile.gettempdir()) / "size_gate_selftest"
    if base.is_dir():
        shutil.rmtree(base, ignore_errors=True)


def main() -> int:
    tests = [
        (name, fn)
        for name, fn in sorted(globals().items())
        if name.startswith("t_") and callable(fn)
    ]
    for name, fn in tests:
        check(name, fn)

    _cleanup()

    # 自检用例数下限：把 t_ 改名或删掉用例会让自检"通过 0 / 0"并返回 0，
    # 那等于门禁被静默解除。宁可失败也不要假绿。
    # 当前 31 条：新增前端超长行、统计失败两条用例后，下限随之抬到 31。
    MIN_CASES = 31
    if len(tests) < MIN_CASES:
        print(f"自检用例数 {len(tests)} < {MIN_CASES}，自检被削弱。")
        print("可执行用例：" + ", ".join(name for name, _ in tests))
        return 1

    print(f"通过 {len(PASSED)} / {len(tests)}")
    if FAILED:
        print("\n失败：")
        for item in FAILED:
            print(f"  - {item}")
        return 1
    print("OK: 体量门禁自检全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
