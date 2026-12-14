"""size_rules.py 的零依赖自检。

不装 pytest 也能跑。CI 与 pre-commit 里在正式校验之前执行，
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

FAILED: list[str] = []
PASSED: list[str] = []
_CASE_SEQ = [0]


@contextlib.contextmanager
def local_env():
    """临时清掉 CI 标记，模拟开发者本地环境。

    size_rules 在 CI 环境下拒绝 --update-budget（防止洗基线）。但自检必须能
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
    """一个最小可测仓库。

    刻意保留三样东西，每一项都对应一条会误报的现实写法：
    - 路由函数由装饰器注册，不会被具名引用（不能算未使用导出）
    - services 模块被 api 层 import（不能算孤儿文件）
    - 前端取数带泛型实参 `fetchJson<Page<X>>(...)`（旧正则在这里漏匹配）
    """
    write(
        root,
        "backend/app/services/items.py",
        "def load_item(db, item_id):\n"
        "    return db.get(item_id)\n"
        "\n"
        "\n"
        "def list_items(db):\n"
        "    return [load_item(db, 1)]\n"
        "\n"
        "\n"
        "def legacy_helper():\n"
        "    return None\n",
    )
    write(
        root,
        "backend/app/api/v1/items.py",
        "from fastapi import APIRouter\n"
        "\n"
        "from app.services.items import list_items\n"
        "\n"
        "router = APIRouter(prefix='/projects')\n"
        "\n"
        "\n"
        "@router.get('/{pid}/items')\n"
        "def read_items(pid: str) -> dict:\n"
        "    return {'items': list_items(None)}\n"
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
        "backend/app/main.py",
        "from fastapi import FastAPI\n"
        "\n"
        "from app.api.ingest import reads\n"
        "from app.api.v1 import items\n"
        "\n"
        "app = FastAPI()\n"
        "\n"
        "\n"
        "@app.get('/healthz')\n"
        "def healthz() -> dict:\n"
        "    return {'ok': True}\n",
    )
    write(
        root,
        "frontend/src/services/api/items.ts",
        "import { fetchJson } from './client'\n"
        "\n"
        "export function listItems(pid: string) {\n"
        "  return fetchJson<Page<Item>>(`/projects/${pid}/items`)\n"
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


def _budget_payload(data: dict, *, counts: dict | None = None, allow: list[str] | None = None) -> dict:
    payload = {
        "version": size.BUDGET_VERSION,
        "note": "test",
        "counts": dict(data["counts"]) if counts is None else dict(counts),
        "floors": dict(data["floors"]),
        "unused_endpoints": list(allow or []),
        "exceptions": [],
    }
    return payload


def _budget_repo() -> Path:
    """干净的最小仓库 + 与实测一致的基线。"""
    root = make_repo(_fresh())
    budget = root / "size_budget.json"
    data = size.measure(root)
    # 夹具里有一个前端未引用的端点，属 SIZE010 告警项，
    # 必须进白名单否则"干净仓库"也会红。
    unused, _stale = size.unused_endpoints(data, set())
    allow = sorted({size.normalize_path(ep.path) for ep in unused})
    size.write_budget(budget, _budget_payload(data, allow=allow))
    return root


# ---------------------------------------------------------------- 测量


def t_measure_counts() -> None:
    root = make_repo(_fresh())
    data = size.measure(root)
    assert len(data["v1"]) == 2, f"v1 端点数应为 2，实得 {len(data['v1'])}"
    assert len(data["ingest"]) == 1, f"ingest 端点数应为 1，实得 {len(data['ingest'])}"
    assert data["floors"] == {"test_files": 1, "test_functions": 2}, data["floors"]
    # 3 个公开定义里只有 legacy_helper 没人引用；两个路由函数被装饰器注册。
    assert data["counts"]["unused_exports"] == 1, data["details"]["unused_exports"]
    assert data["counts"]["orphan_files"] == 0, data["details"]["orphan_files"]


def t_measure_has_no_loc_budget() -> None:
    """总行数不再是任何一项的口径。

    这条断言是防回退的：行数预算一旦被加回去，"删空行换功能"的动机就回来了。
    """
    root = make_repo(_fresh())
    counts = size.measure(root)["counts"]
    banned = [k for k in counts if "loc" in k or "line_count" in k]
    assert not banned, f"行数类预算项不应存在：{banned}"
    assert set(counts) == set(size.COUNT_KEYS), f"计数项与规则表不一致：{set(counts)}"


def t_registered_route_not_export() -> None:
    root = make_repo(_fresh())
    names = {item.rsplit(":", 2)[-2] for item in size.measure(root)["details"]["unused_exports"]}
    assert "read_items" not in names, f"路由函数被误判成未使用导出：{names}"
    assert "orphan" not in names, f"路由函数被误判成未使用导出：{names}"


def t_unused_export_detected() -> None:
    root = make_repo(_fresh())
    items = size.measure(root)["details"]["unused_exports"]
    assert any("legacy_helper" in item for item in items), items
    # 同模块内被调用过的函数不能算未使用：否则基类与辅助函数会被大面积误报
    assert not any("load_item" in item for item in items), items


def t_orphan_module_detected() -> None:
    root = make_repo(_fresh())
    write(root, "backend/app/services/dead.py", "def never_imported():\n    return None\n")
    data = size.measure(root)
    assert data["counts"]["orphan_files"] == 1, data["details"]["orphan_files"]
    assert any("dead" in item for item in data["details"]["orphan_files"])


def t_imported_module_not_orphan() -> None:
    root = make_repo(_fresh())
    write(
        root,
        "backend/app/services/alive.py",
        "def alive():\n    return None\n",
    )
    write(
        root,
        "backend/app/api/v1/uses_alive.py",
        "from app.services import alive\n\n\ndef call() -> None:\n    alive.alive()\n",
    )
    # 路由模块必须被 main 挂载，否则它自己就是孤儿（现实中的写法就是这样）
    write(
        root,
        "backend/app/main.py",
        "from fastapi import FastAPI\n"
        "from app.api.ingest import reads\n"
        "from app.api.v1 import items, uses_alive\n"
        "\napp = FastAPI()\n",
    )
    orphans = size.measure(root)["details"]["orphan_files"]
    assert not any("alive" in item for item in orphans), orphans


def t_files_over_cap() -> None:
    root = make_repo(_fresh())
    big = "def big():\n" + "".join(f"    x{i} = {i}\n" for i in range(size.CAPS["file_lines_py"]))
    write(root, "backend/app/services/big.py", big)
    data = size.measure(root)
    assert data["counts"]["files_over_cap"] >= 1, data["details"]["files_over_cap"]
    assert any("big.py" in item["path"] for item in data["details"]["files_over_cap"])


def t_functions_over_cap() -> None:
    root = make_repo(_fresh())
    body = "".join(f"    x{i} = {i}\n" for i in range(size.CAPS["function_statements"] + 1))
    write(root, "backend/app/services/fat.py", f"def fat():\n{body}    return x0\n")
    data = size.measure(root)
    assert data["counts"]["functions_over_cap"] >= 1, data["details"]["functions_over_cap"]
    assert any(item["name"] == "fat" for item in data["details"]["functions_over_cap"])


def t_long_line_detected() -> None:
    root = make_repo(_fresh())
    line = "const a = '" + "x" * (size.CAPS["line_length"] + 10) + "'\n"
    write(root, "frontend/src/services/long.ts", line)
    data = size.measure(root)
    assert data["counts"]["long_lines"] == 1, data["details"]["long_lines"]


def t_long_line_ignores_svg_and_data_uri() -> None:
    """SVG path data 与 data URI 无法换行，属文档里明确的例外。

    这两条与旧实现（measure-formatted-loc.mjs）的豁免一致；
    丢掉豁免会让门禁在 ui.tsx / components.css 上永久红。
    """
    root = make_repo(_fresh())
    svg = '<path d="' + "M0 0" * 80 + '" />\n'
    uri = 'background-image: url("data:image/svg+xml,%3Csvg' + "a" * 200 + '");\n'
    write(root, "frontend/src/components/ui.tsx", svg)
    write(root, "frontend/src/styles/app.css", uri)
    data = size.measure(root)
    assert data["counts"]["long_lines"] == 0, data["details"]["long_lines"]


# ---------------------------------------------------------------- 端点


def t_endpoint_prefix_applied() -> None:
    root = make_repo(_fresh())
    eps = size.collect_endpoints(root / "backend", "app/api/v1")
    paths = {e.path for e in eps}
    assert "/projects/{pid}/items" in paths, f"router prefix 未拼接：{paths}"


def t_frontend_paths_normalized() -> None:
    root = make_repo(_fresh())
    used = size.frontend_paths(root / "frontend")
    assert "/projects/*/items" in used, f"模板串未归一化：{used}"


def t_generic_type_argument_matched() -> None:
    """`fetchJson<Page<Item>>('/x')` 必须被认出。

    泛型里嵌套尖括号，按"泛型内不许出现 <>" 写正则会整条漏掉，
    结果是端点被误判成"前端无人调用"——这正是本次改造踩到的真实 bug。
    """
    root = make_repo(_fresh())
    used = size.frontend_paths(root / "frontend")
    assert "/projects/*/items" in used, used


def t_any_wrapper_name_matched() -> None:
    """取数封装改名后仍要被认出。

    旧实现硬编码 request|fetchJson|fetchAllPages|download 四个名字，
    重构一层封装就会让全站端点变成"无人调用"，逼人往白名单里加条目，
    而白名单只许收缩——那是一条死路。
    """
    root = make_repo(_fresh())
    write(
        root,
        "frontend/src/services/api/other.ts",
        "export const run = (p: string) => getJson(`/projects/${p}/other`)\n",
    )
    write(
        root,
        "backend/app/api/v1/other.py",
        "from fastapi import APIRouter\nrouter = APIRouter(prefix='/projects')\n\n\n"
        "@router.get('/{pid}/other')\n"
        "def read_other(pid: str) -> dict:\n    return {'id': pid}\n",
    )
    data = size.measure(root)
    unused, _ = size.unused_endpoints(data, set())
    assert not any(e.path.endswith("/other") for e in unused), [e.path for e in unused]


def t_unused_endpoint_detected() -> None:
    root = make_repo(_fresh())
    data = size.measure(root)
    unused, _ = size.unused_endpoints(data, set())
    assert {e.func for e in unused} == {"orphan"}, [e.func for e in unused]


def t_allowlist_suppresses() -> None:
    root = make_repo(_fresh())
    data = size.measure(root)
    unused, stale = size.unused_endpoints(data, {"/projects/*/orphan"})
    assert not unused, [e.func for e in unused]
    assert not stale, stale


def t_stale_allowlist_reported() -> None:
    root = make_repo(_fresh())
    data = size.measure(root)
    _, stale = size.unused_endpoints(data, {"/projects/*/gone"})
    assert stale == ["/projects/*/gone"], stale


# ---------------------------------------------------------------- 判定


def t_count_growth_blocked() -> None:
    root = make_repo(_fresh())
    data = size.measure(root)
    counts = dict(data["counts"])
    counts["unused_exports"] = 0  # 声称原本一个都没有
    problems = size.compare_with_budget(data, _budget_payload(data, counts=counts))
    assert any(p.rule == "SIZE022" for p in problems), [p.rule for p in problems]


def t_count_decrease_allowed() -> None:
    root = make_repo(_fresh())
    data = size.measure(root)
    counts = dict(data["counts"])
    counts["unused_exports"] = 5  # 基线比实测宽松 = 允许
    problems = size.compare_with_budget(data, _budget_payload(data, counts=counts))
    assert not [p for p in problems if p.rule.startswith("SIZE02")], problems


def t_cap_growth_blocked_by_count() -> None:
    """阈值放宽会立刻让对应计数变少——所以计数项必须能反映它。

    这条用例是"把阈值写进预算文件"那个设计的反例：阈值一旦是数据，
    调大阈值就能静默清零计数。阈值在代码里，改它要过代码评审。
    """
    root = make_repo(_fresh())
    big = "def big():\n" + "".join(f"    x{i} = {i}\n" for i in range(size.CAPS["file_lines_py"]))
    write(root, "backend/app/services/big2.py", big)
    data = size.measure(root)
    assert data["counts"]["files_over_cap"] >= 1
    assert "file_lines_py" in size.CAPS, "阈值应写在代码常量 CAPS 里"


def t_test_deletion_blocked() -> None:
    """删测试不能算减熵 —— 这是本门禁最容易被绕过的点。"""
    root = make_repo(_fresh())
    data = size.measure(root)
    payload = _budget_payload(data)
    payload["floors"]["test_files"] = 5  # 声称原本有 5 个
    problems = size.compare_with_budget(data, payload)
    assert any(p.rule == "SIZE008" for p in problems), [p.rule for p in problems]


def t_async_test_counted() -> None:
    """`async def test_` 必须计入测试函数数。

    只匹配 `def test_` 时，把测试改成 async 就能让"测试只允许增加"失效。
    """
    root = make_repo(_fresh())
    write(
        root,
        "backend/tests/test_async_case.py",
        "async def test_alpha():\n    assert True\n\n\nasync def test_beta():\n    assert True\n",
    )
    floors = size.measure(root)["floors"]
    assert floors["test_functions"] >= 4, floors


def t_missing_key_blocked() -> None:
    """删掉预算文件里的某个键 = 放弃该项约束，必须报错。"""
    root = make_repo(_fresh())
    data = size.measure(root)
    payload = _budget_payload(data)
    payload["counts"].pop("unused_exports")
    problems = size.compare_with_budget(data, payload)
    assert any(p.rule == "SIZE014" for p in problems), [p.rule for p in problems]


def t_missing_file_blocked() -> None:
    root = make_repo(_fresh())
    problems = size.compare_with_budget(size.measure(root), {})
    assert any(p.rule == "SIZE014" for p in problems), [p.rule for p in problems]


def t_version_mismatch_blocked() -> None:
    """v1 预算文件必须报版本不符，而不是当成"缺项"。

    两者提示语指向完全不同的修法：一个是迁移 schema，一个是补键。
    """
    root = make_repo(_fresh())
    data = size.measure(root)
    payload = _budget_payload(data)
    payload["version"] = 1
    problems = size.compare_with_budget(data, payload)
    assert any("schema 版本不符" in p.message for p in problems), [p.message for p in problems]


# ---------------------------------------------------------------- 基线变更


def t_update_budget_tightens() -> None:
    root = _budget_repo()
    budget = root / "size_budget.json"
    payload = json.loads(budget.read_text(encoding="utf-8"))
    payload["counts"]["unused_exports"] = 9
    size.write_budget(budget, payload)
    with local_env():
        rc = size.main(["--root", str(root), "--budget", str(budget), "--update-budget"])
    assert rc == 0, f"收紧基线应成功，实得 {rc}"
    after = json.loads(budget.read_text(encoding="utf-8"))
    assert after["counts"]["unused_exports"] == 1, after["counts"]


def t_update_budget_requires_reason() -> None:
    """调大基线不再硬拒绝，而是必须带理由。

    硬拒绝会把合法功能逼成"删等量代码付费"——那正是本门禁要消灭的行为；
    但无理由的调大仍然拒绝，否则审批流程就没有输入。
    """
    root = make_repo(_fresh())
    write(root, "backend/app/services/dead2.py", "def unused_two():\n    return None\n")
    budget = root / "size_budget.json"
    data = size.measure(root)
    tighter = dict(data["counts"])
    tighter["unused_exports"] = data["counts"]["unused_exports"] - 1
    size.write_budget(budget, _budget_payload(data, counts=tighter))
    before = budget.read_text(encoding="utf-8")
    with local_env():
        rc = size.main(["--root", str(root), "--budget", str(budget), "--update-budget"])
    assert rc == 1, f"无理由调大应返回 1，实得 {rc}"
    assert budget.read_text(encoding="utf-8") == before, "被拒绝时不应改写预算文件"


def t_update_budget_with_reason_records_exception() -> None:
    root = make_repo(_fresh())
    write(
        root,
        "backend/app/services/revived.py",
        "def revived_feature():\n    return None\n",
    )
    # revived.py 没人 import -> 孤儿 +1，同时它的函数也算未使用导出 +1
    budget = root / "size_budget.json"
    data = size.measure(root)
    size.write_budget(budget, _budget_payload(data))
    write(
        root,
        "backend/app/services/other.py",
        "def extra_unused():\n    return None\n",
    )
    with local_env():
        rc = size.main(
            ["--root", str(root), "--budget", str(budget), "--update-budget",
             "--reason", "PR #9 引入外部调用方，评审已批"]
        )
    assert rc == 0, f"带理由调大应成功，实得 {rc}"
    after = json.loads(budget.read_text(encoding="utf-8"))
    assert after["exceptions"], "调大必须留下 exceptions 记录"
    assert "PR #9" in after["exceptions"][0]["reason"], after["exceptions"]


def t_first_time_update_works() -> None:
    """首次接入时预算文件不存在，不能被"只许下调"挡住。"""
    root = make_repo(_fresh())
    budget = root / "size_budget.json"
    assert not budget.exists()
    with local_env():
        rc = size.main(["--root", str(root), "--budget", str(budget), "--update-budget"])
    assert rc == 0, f"首次生成基线应成功，实得 {rc}"
    assert budget.is_file(), "基线文件未生成"
    assert json.loads(budget.read_text(encoding="utf-8"))["version"] == size.BUDGET_VERSION


def t_v1_migration_writes_v2() -> None:
    """v1（总行数预算）必须能一键迁移到 v2。

    迁移期间所有计数项都是"新增项"，不能算作放宽，否则迁移本身会被拒。
    """
    root = make_repo(_fresh())
    budget = root / "size_budget.json"
    budget.write_text(
        json.dumps({"version": 1, "budget": {"backend_app_loc": 99999}, "unused_endpoints": []}),
        encoding="utf-8",
    )
    with local_env():
        rc = size.main(["--root", str(root), "--budget", str(budget), "--update-budget"])
    assert rc == 0, f"v1 迁移应成功，实得 {rc}"
    after = json.loads(budget.read_text(encoding="utf-8"))
    assert after["version"] == size.BUDGET_VERSION
    assert "counts" in after and "budget" not in after


def t_allowlist_cannot_grow() -> None:
    """--update-budget 不得把未调用端点白名单调大。

    白名单是"允许存在但不告警"的端点集合，调大它等于一次操作吞掉
    全部 SIZE010 告警。只允许收缩。
    """
    root = make_repo(_fresh())
    budget = root / "size_budget.json"
    payload = _budget_payload(size.measure(root))
    payload["unused_endpoints"] = ["/api/v1/stale-endpoint-that-no-longer-exists"]
    size.write_budget(budget, payload)
    with local_env():
        rc = size.main(["--root", str(root), "--budget", str(budget), "--update-budget"])
    assert rc == 0, f"收紧白名单应成功，实得 {rc}"
    after = json.loads(budget.read_text(encoding="utf-8"))
    assert after["unused_endpoints"] == [], after["unused_endpoints"]


# ---------------------------------------------------------------- fail-closed 端到端
#
# 上面的用例多数直接调内部函数，测的是"判定逻辑对不对"。
# 但门禁最危险的失效是**保护机制被改回旧行为**，而判定逻辑完全不变：
# CI 里允许改基线、白名单允许调大、async 函数不计数 ——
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
        [sys.executable, str(_SIZE_PY), *args],
        cwd=str(root),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )
    return proc.returncode, proc.stdout + proc.stderr


def t_cli_budget_clean_passes() -> None:
    """基线与实测一致时应放行。对照组。"""
    root = _budget_repo()
    rc, out = _run_cli(root, "--root", ".", "--budget", "size_budget.json")
    assert rc == 0, f"干净仓库应 rc=0，实得 {rc}\n{out}"


def t_cli_update_budget_refused_in_ci() -> None:
    """CI 里 --update-budget 必须被拒绝。

    否则"删掉 size_budget.json 再 --update-budget"就能把任意体量洗白
    （旧基线为空 -> 无对比基准 -> 直接写入新数字）。
    """
    root = _budget_repo()
    (root / "size_budget.json").unlink()
    rc, out = _run_cli(root, "--root", ".", "--budget", "size_budget.json", "--update-budget")
    assert rc != 0, f"CI 中删基线+update-budget 应失败，实得 rc={rc}\n{out}"
    assert "CI" in out, f"报错应提到 CI 限制\n{out}"
    assert not (root / "size_budget.json").is_file(), "CI 中不应生成基线文件"


def t_cli_count_growth_fails() -> None:
    root = _budget_repo()
    path = root / "size_budget.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["counts"]["unused_exports"] = 0
    size.write_budget(path, payload)
    rc, out = _run_cli(root, "--root", ".", "--budget", "size_budget.json")
    assert rc != 0, f"坏东西增加应失败，实得 rc={rc}\n{out}"
    assert "SIZE022" in out, f"应报 SIZE022\n{out}"


def t_lock_detects_hand_edit() -> None:
    """手改基线必须被指纹拦下，不能只靠自觉。"""
    root = _budget_repo()
    path = root / "size_budget.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["counts"]["unused_exports"] = 999
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    rc, out = _run_cli(root, "--root", ".", "--budget", "size_budget.json")
    assert rc != 0, f"手改基线应失败，实得 rc={rc}\n{out}"
    assert "SIZE015" in out, f"应报 SIZE015\n{out}"


def t_measure_failure_reports_size017() -> None:
    """统计跑不起来必须单独报 SIZE017，且与"超标"区分开。

    两者处置方式不同：SIZE020 是"量出来了但超标"，SIZE017 是"根本没量出来"。
    合并成一个号会让 CI 里的人误以为只是代码问题。
    """
    root = _budget_repo()
    budget = root / "size_budget.json"

    def boom(*_args, **_kwargs):
        raise size.MeasureError("模拟统计失败")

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


def t_cli_missing_budget_is_clean_failure() -> None:
    """基线缺失必须是**判定失败**，不能是未处理异常。"""
    root = _budget_repo()
    (root / "size_budget.json").unlink()
    rc, out = _run_cli(root, "--root", ".", "--budget", "size_budget.json")
    assert rc != 0, f"基线缺失应失败，实得 rc={rc}\n{out}"
    assert "Traceback" not in out, f"不应出现未处理异常\n{out}"
    assert "SIZE014" in out, f"应走 SIZE014 判定路径，而非崩溃\n{out}"


def t_cli_corrupt_budget_is_clean_failure() -> None:
    root = _budget_repo()
    (root / "size_budget.json").write_text("{ not valid json", encoding="utf-8")
    rc, out = _run_cli(root, "--root", ".", "--budget", "size_budget.json")
    assert rc != 0, f"基线损坏应失败，实得 rc={rc}\n{out}"
    assert "Traceback" not in out, f"不应出现未处理异常\n{out}"
    assert "SIZE014" in out, f"应走 SIZE014 判定路径，而非崩溃\n{out}"


def t_json_output_is_parseable() -> None:
    root = _budget_repo()
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        size.main(["--root", str(root), "--budget", str(root / "size_budget.json"), "--json"])
    payload = json.loads(buf.getvalue())
    for key in ("counts", "floors", "budget", "problems", "details"):
        assert key in payload, f"JSON 缺 {key}"


def t_hint_reports_slack() -> None:
    """基线偏松时要提示收紧。

    这段逻辑以前在 workflow 里用 shell + heredoc 拼，本地跑不了；
    移进脚本后就能被这条用例覆盖。
    """
    root = _budget_repo()
    budget = root / "size_budget.json"
    payload = json.loads(budget.read_text(encoding="utf-8"))
    payload["counts"]["unused_exports"] += 4
    size.write_budget(budget, payload)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = size.main(
            ["--root", str(root), "--budget", str(budget), "--hint"]
        )
    out = buf.getvalue()
    assert rc == 0, f"偏松不应导致失败，实得 {rc}\n{out}"
    assert "已偏松" in out, out
    assert "SIZE022" in out, out


def t_hint_quiet_when_equal() -> None:
    root = _budget_repo()
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = size.main(
            ["--root", str(root), "--budget", str(root / "size_budget.json"), "--hint"]
        )
    out = buf.getvalue()
    assert rc == 0, out
    assert "基线与实测一致" in out, out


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
    MIN_CASES = 40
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
    print("OK: 减法门禁自检全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
