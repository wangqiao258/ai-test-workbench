"""零依赖自检：不装 pytest 也能验证检查器本身是否正确。

CI 里跑它，保证"检查器自己没坏"。检查器失效比没有检查器更危险。
"""

from __future__ import annotations

import sys
import tempfile
import textwrap
import traceback
from pathlib import Path

# 不依赖 tests/ 成为 Python 包：直接把检查器所在目录加入 sys.path。
# 这样接入时无需新增 tests/__init__.py，不会改变仓库原有 pytest 收集行为。
_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE))

import arch_rules as rules  # noqa: E402

FAILED: list[str] = []
PASSED: list[str] = []


def check(name: str, fn) -> None:
    try:
        fn()
        PASSED.append(name)
    except AssertionError as exc:
        FAILED.append(f"{name}: {exc}")
    except Exception:
        FAILED.append(f"{name}: 异常\n{traceback.format_exc()}")


def write(root: Path, rel: str, content: str) -> Path:
    path = root / rel
    # 逐级创建：某些沙箱对递归 mkdir(parents=True) 会拒绝
    current = root
    for part in path.parent.relative_to(root).parts:
        current = current / part
        if not current.is_dir():
            current.mkdir()
    path.write_text(textwrap.dedent(content).lstrip("\n"), encoding="utf-8")
    return path


LOADER = '''
    def _load_finding(db, project_id, finding_id):
        finding = db.scalar(select(Finding).where(Finding.project_id == project_id))
        if finding is None:
            raise ApiError(404, "finding_not_found", "AI finding 不存在")
        return finding
'''


def make_repo(root: Path) -> Path:
    write(root, "backend/app/api/v1/runs.py", "def run_out(run):\n    return {'id': run.id}\n")
    write(
        root,
        "backend/app/api/v1/projects.py",
        """
        from app.api.v1.runs import run_out

        def summary():
            return run_out(None)
        """,
    )
    write(
        root,
        "backend/app/services/bad_service.py",
        """
        from app.api.v1.projects import summary

        def do_work():
            return summary()
        """,
    )
    write(root, "backend/app/api/v1/findings.py", LOADER)
    write(root, "backend/app/api/ingest/review_read.py", LOADER)
    write(
        root,
        "backend/app/api/v1/cases.py",
        """
        from fastapi import APIRouter
        router = APIRouter()

        @router.get("")
        def list_cases(db):
            conditions = []
            cases = db.scalars(select(TestCase).where(*conditions))
            rows = db.execute(select(Marker))
            total = db.scalar(select(func.count(TestCase.id)))
            page = db.scalars(select(TestCase).limit(10))
            return {"c": cases, "r": rows, "t": total, "p": page}
        """,
    )
    write(
        root,
        "backend/app/services/projects.py",
        '''
        def get_project_or_404(db, project_id):
            project = db.get(Project, project_id)
            if project is None:
                raise ApiError(404, "project_not_found", "项目不存在")
            return project
        ''',
    )
    return root


_CASE_SEQ = [0]


def _fresh() -> Path:
    # 夹具必须放在两个地方之外：
    #   1. tests/architecture —— 检查器跳过自身目录
    #   2. .arch_selftest_work —— 检查器跳过自检残留目录
    # 因此用独立的临时目录，且每次自检结束由 _cleanup 删除。
    base = Path(tempfile.gettempdir()) / "arch_gate_selftest"
    base.mkdir(parents=True, exist_ok=True)
    while True:
        _CASE_SEQ[0] += 1
        candidate = base / f"case{_CASE_SEQ[0]:03d}"
        if not candidate.exists():
            candidate.mkdir()
            return make_repo(candidate)


# ---------------------------------------------------------------- 能抓

def t_arch001() -> None:
    report = rules.run_checks(_fresh())
    hits = [v for v in report.violations if v.rule == "ARCH001"]
    assert hits, "未检测到 api 横向 import"
    assert any("app.api.v1.runs" in v.message for v in hits), hits[0].message


def t_arch002() -> None:
    report = rules.run_checks(_fresh())
    assert [v for v in report.violations if v.rule == "ARCH002"], "未检测到反向依赖"


# ---------------------------------------------------------------- 相对 import

def t_relative_import_arch001() -> None:
    """相对 import 不能成为绕过 ARCH001 的后门。

    `from ..v1.runs import x` 的 node.module 是 "v1.runs"（不含 app. 前缀），
    旧实现 _layer() 返回 None 直接跳过 —— 写成相对 import 就完全漏报。
    """
    root = _fresh()
    write(
        root,
        "backend/app/api/v1/projects.py",
        """
        from ..v1.runs import run_out

        def summary():
            return run_out(None)
        """,
    )
    report = rules.run_checks(root)
    hits = [v for v in report.violations if v.rule == "ARCH001"]
    assert hits, "相对 import 绕过了 ARCH001"
    assert any("app.api.v1.runs" in v.message for v in hits), hits[0].message


def t_relative_import_arch002() -> None:
    """services 用相对 import 依赖 api 同样要被抓。"""
    root = _fresh()
    write(
        root,
        "backend/app/services/bad_service.py",
        """
        from ..api.v1.projects import summary

        def do_work():
            return summary()
        """,
    )
    report = rules.run_checks(root)
    hits = [v for v in report.violations if v.rule == "ARCH002"]
    assert hits, "相对 import 绕过了 ARCH002"
    assert any("app.api.v1.projects" in v.message for v in hits), hits[0].message


def t_relative_import_matches_absolute() -> None:
    """相对 import 与绝对 import 必须得到完全相同的判定。

    这是修复的核心不变式：解析相对 import 不是"引入新规则"，而是让
    相对写法不再成为绕过检查的后门。如果两者行为不一致，说明解析有 bug。
    """
    root = _fresh()
    write(
        root,
        "backend/app/api/v1/rel_case.py",
        """
        from ..v1.runs import run_out

        def use():
            return run_out(None)
        """,
    )
    write(
        root,
        "backend/app/api/v1/abs_case.py",
        """
        from app.api.v1.runs import run_out

        def use():
            return run_out(None)
        """,
    )
    report = rules.run_checks(root)
    rel_hits = [v for v in report.violations if v.rule == "ARCH001" and "rel_case" in v.path]
    abs_hits = [v for v in report.violations if v.rule == "ARCH001" and "abs_case" in v.path]
    assert rel_hits, "相对 import 未被 ARCH001 抓到"
    assert abs_hits, "绝对 import 未被 ARCH001 抓到"
    assert len(rel_hits) == len(abs_hits), (
        f"相对/绝对 import 判定不一致：相对 {len(rel_hits)} 条，绝对 {len(abs_hits)} 条"
    )


def t_relative_import_own_submodule_ok() -> None:
    """导入自己的子模块仍应放行（与绝对写法一致）。"""
    root = _fresh()
    write(root, "backend/app/api/v1/runs/foo.py", "bar = 1\n")
    write(
        root,
        "backend/app/api/v1/runs.py",
        """
        from .runs.foo import bar

        def use():
            return bar
        """,
    )
    report = rules.run_checks(root)
    hits = [v for v in report.violations if v.rule == "ARCH001" and "runs.py" in v.path]
    assert not hits, f"导入自己的子模块被误报：{hits}"



def t_relative_import_level_overflow() -> None:
    """层级越界的相对 import 必须报 ARCH902，不能静默跳过。"""
    root = _fresh()
    write(
        root,
        "backend/app/api/v1/broken.py",
        """
        from .....nowhere import thing

        def f():
            return thing
        """,
    )
    report = rules.run_checks(root)
    assert [v for v in report.violations if v.rule == "ARCH902"], "层级越界未报 ARCH902"


def t_relative_import_from_dot_import() -> None:
    """`from . import mod` 应解析为子模块，而不是退化成包本身。"""
    assert rules.resolve_import_from(
        "app.api.v1.runs",
        _fake_import_from(level=1, module=None, names=["cases"]),
        None,
    ) == [("app.api.v1.cases", 0)]


def _fake_import_from(level: int, module: str | None, names: list[str]):
    import ast as _ast

    node = _ast.ImportFrom(module=module, names=[_ast.alias(name=n) for n in names], level=level)
    node.lineno = 0
    return node


def t_resolve_import_from_levels() -> None:
    """相对层级回溯的正确性（纯函数级验证）。"""
    # level=1 从 app.services 回到 app.services
    assert rules.resolve_import_from(
        "app.services.review", _fake_import_from(1, "db", []), None
    ) == [("app.services.db", 0)]
    # level=2 从 app.services 回到 app
    assert rules.resolve_import_from(
        "app.services.review", _fake_import_from(2, "core.config", []), None
    ) == [("app.core.config", 0)]
    # level=3 从 app.api.v1 回到 app
    assert rules.resolve_import_from(
        "app.api.v1.runs", _fake_import_from(3, "services.review", []), None
    ) == [("app.services.review", 0)]
    # 绝对 import 原样返回
    assert rules.resolve_import_from(
        "app.api.v1.runs", _fake_import_from(0, "app.services.x", []), None
    ) == [("app.services.x", 0)]



def t_arch005() -> None:
    report = rules.run_checks(_fresh())
    hits = [v for v in report.violations if v.rule == "ARCH005"]
    assert hits, "未检测到跨文件精确副本"
    assert "_load_finding" in hits[0].message, hits[0].message


def t_arch007() -> None:
    report = rules.run_checks(_fresh())
    hits = [v for v in report.violations if v.rule == "ARCH007"]
    assert hits, "未检测到路由内查询编排"
    assert "list_cases" in hits[0].message


def t_arch008() -> None:
    report = rules.run_checks(_fresh())
    assert [v for v in report.violations if v.rule == "ARCH008"], "未检测到薄 service"


# ---------------------------------------------------------------- 假修复拦不住

def t_rename_function() -> None:
    root = _fresh()
    before = len([v for v in rules.run_checks(root).violations if v.rule in {"ARCH005", "ARCH006"}])
    write(
        root,
        "backend/app/api/v1/findings.py",
        '''
        def _fetch_finding_or_404(db, project_id, finding_id):
            finding = db.scalar(select(Finding).where(Finding.project_id == project_id))
            if finding is None:
                raise ApiError(404, "finding_not_found", "AI finding 不存在")
            return finding
        ''',
    )
    after = len([v for v in rules.run_checks(root).violations if v.rule in {"ARCH005", "ARCH006"}])
    assert after >= before, f"改名后计数从 {before} 降到 {after}，可被绕过"


def t_rename_locals() -> None:
    root = _fresh()
    before = len([v for v in rules.run_checks(root).violations if v.rule == "ARCH005"])
    write(
        root,
        "backend/app/api/v1/findings.py",
        '''
        def _load_finding(db, project_id, finding_id):
            row = db.scalar(select(Finding).where(Finding.project_id == project_id))
            if row is None:
                raise ApiError(404, "finding_not_found", "AI finding 不存在")
            return row
        ''',
    )
    after = len([v for v in rules.run_checks(root).violations if v.rule == "ARCH005"])
    assert after >= before, f"改局部变量后计数从 {before} 降到 {after}，可被绕过"


def _dup_footprint(root: Path) -> tuple[int, int]:
    """返回 (重复组数, 参与重复的函数总数)。

    假修复的特征：组数不变但函数总数上升（多复制了一份）；
    真修复的特征：组数下降。
    """
    import re as _re

    report = rules.run_checks(root)
    groups = 0
    members = 0
    for violation in report.violations:
        if violation.rule not in {"ARCH005", "ARCH006"}:
            continue
        groups += 1
        found = _re.search(r"(\d+)\s*处", violation.message)
        if found:
            members += int(found.group(1))
    return groups, members


def t_move_to_third_file() -> None:
    root = _fresh()
    groups_before, members_before = _dup_footprint(root)
    write(root, "backend/app/api/v1/findings.py", LOADER)
    write(root, "backend/app/api/ingest/review_read.py", LOADER)
    write(root, "backend/app/api/v1/helpers.py", LOADER)
    groups_after, members_after = _dup_footprint(root)
    assert members_after > members_before, (
        f"挪到第三个文件后参与重复的函数数应增加：{members_before} -> {members_after}"
    )


def t_real_merge() -> None:
    root = _fresh()
    groups_before, members_before = _dup_footprint(root)
    write(
        root,
        "backend/app/services/review.py",
        LOADER,
    )
    write(root, "backend/app/api/v1/findings.py", "from app.services.review import _load_finding\n")
    write(root, "backend/app/api/ingest/review_read.py", "from app.services.review import _load_finding\n")
    groups_after, members_after = _dup_footprint(root)
    assert members_after < members_before, (
        f"真正合并后参与重复的函数数必须下降：{members_before} -> {members_after}"
    )


# ---------------------------------------------------------------- 抑制注释

def t_suppression_needs_reason() -> None:
    root = _fresh()
    write(root, "backend/app/api/v1/legacy.py", "def thing():  # arch: ignore rule=ARCH001\n    return 1\n")
    report = rules.run_checks(root)
    assert [v for v in report.violations if v.rule == "ARCH901"], "无理由抑制未被拒绝"


def t_valid_suppression() -> None:
    root = _fresh()
    write(
        root,
        "backend/app/api/v1/legacy.py",
        "def thing():  # arch: ignore rule=ARCH001 reason=历史遗留 until=2027-01-01\n    return 1\n",
    )
    report = rules.run_checks(root)
    assert not [v for v in report.violations if v.rule == "ARCH901"], "合规抑制被误报"


# ---------------------------------------------------------------- fail-closed 端到端
#
# 上面所有用例都是"直接调内部函数"，测的是规则判定逻辑。
# 但门禁最危险的失效模式不在判定逻辑，而在**保护机制本身被改回旧行为**：
#   load_baseline 缺失时返回 {}、lock 缺失时自动生成、指纹不比对、
#   --update-baseline 允许调大 —— 这些都不改变任何一条规则的判定结果，
#   所以函数级用例全部通过，而 CI 已经形同虚设。
#
# 这一组用子进程跑真实 CLI，断言退出码。GitHub 是唯一检测源，
# 只有退出码级别的断言才能真正证明"门禁不会静默放行"。

_RULES_PY = _HERE / "arch_rules.py"


def _run_cli(root: Path, *args: str, ci: bool = True) -> tuple[int, str]:
    """在子进程里跑 arch_rules.py，模拟 CI 环境。"""
    import os
    import subprocess

    env = dict(os.environ)
    if ci:
        env["CI"] = "true"
        env["GITHUB_ACTIONS"] = "true"
    else:
        env.pop("CI", None)
        env.pop("GITHUB_ACTIONS", None)
    proc = subprocess.run(
        [sys.executable, str(_RULES_PY), *args],
        cwd=str(root),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )
    return proc.returncode, proc.stdout + proc.stderr


def _gate_repo() -> Path:
    """一个干净的最小仓库，带合法基线与指纹。

    注意不能用 _fresh()：它会调用 make_repo() 造出带违规的夹具，
    这里的用例需要"零违规"作为对照基线。
    """
    import json

    base = Path(tempfile.gettempdir()) / "arch_gate_selftest"
    base.mkdir(parents=True, exist_ok=True)
    while True:
        _CASE_SEQ[0] += 1
        root = base / f"gate{_CASE_SEQ[0]:03d}"
        if not root.exists():
            root.mkdir()
            break

    # 一个绝对干净的 app 层：无横向依赖、无重复、无胖路由、无薄 service
    write(root, "backend/app/api/v1/runs.py", "def run_out(run):\n    return {'id': run.id}\n")
    # service 必须有多个公开函数且足够长，否则触发 ARCH008（薄 service）
    write(
        root,
        "backend/app/services/review.py",
        """
        def load_case(db, ident):
            row = db.get(object, ident)
            if row is None:
                raise LookupError(ident)
            return row


        def list_cases(db, project_id):
            rows = db.scalars(object())
            return [r for r in rows if r.project_id == project_id]


        def summarize(rows):
            total = len(rows)
            accepted = sum(1 for r in rows if r.accepted)
            return {"total": total, "accepted": accepted}


        def normalize(payload):
            cleaned = {k: v for k, v in payload.items() if v is not None}
            cleaned.setdefault("note", "")
            return cleaned
        """,
    )
    write(root, "backend/app/core/config.py", "TIMEOUT = 30\n")
    write(root, "backend/app/db/session.py", "def make():\n    return None\n")

    baseline = root / "backend" / "arch_baseline.json"
    payload = {
        "version": 2,
        "note": "test",
        "counts": {rule: 0 for rule in rules.RULES},
        "suppressions": [],
    }
    baseline.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lock = baseline.with_name(baseline.name + rules.LOCK_SUFFIX)
    lock.write_bytes((rules.baseline_digest(baseline) + "\n").encode())
    return root


def t_cli_clean_passes() -> None:
    """基线合法且无违规时应放行。这是对照组。"""
    root = _gate_repo()
    rc, out = _run_cli(root, "--root", ".", "--baseline", "backend/arch_baseline.json")
    assert rc == 0, f"干净仓库应 rc=0，实得 {rc}\n{out}"


def t_cli_missing_baseline_fails() -> None:
    """基线缺失必须失败（旧实现返回 {} 会静默放行）。"""
    root = _gate_repo()
    (root / "backend" / "arch_baseline.json").unlink()
    rc, out = _run_cli(root, "--root", ".", "--baseline", "backend/arch_baseline.json")
    assert rc != 0, f"基线缺失应失败，实得 rc={rc}\n{out}"


def t_cli_missing_baseline_is_clean_failure() -> None:
    """基线缺失必须是**判定失败**，不能是未处理异常。

    真实现过：load_baseline 返回 {} 后，check_lock 里的 baseline_digest
    对不存在的文件抛 FileNotFoundError，绕过 except BaselineError，
    变成 traceback。退出码虽然是 1，但那是"程序崩了"不是"判定不可信"——
    一旦有人给 main 加宽异常处理，崩溃消失、门禁同时失效。
    """
    root = _gate_repo()
    (root / "backend" / "arch_baseline.json").unlink()
    rc, out = _run_cli(root, "--root", ".", "--baseline", "backend/arch_baseline.json")
    assert rc != 0, f"应失败，实得 rc={rc}"
    assert "Traceback" not in out, f"不应出现未处理异常\n{out}"
    assert "ARCH014" in out, f"应走 ARCH014 判定路径，而非崩溃\n{out}"


def t_cli_missing_rule_key_fails() -> None:
    """基线缺一条规则键必须失败（删键等于放弃该规则约束）。"""
    import json

    root = _gate_repo()
    path = root / "backend" / "arch_baseline.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["counts"].pop("ARCH001", None)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    # 同步刷新 lock，排除"指纹不匹配"这个更早的失败点，单独验证缺键检查
    lock = path.with_name(path.name + rules.LOCK_SUFFIX)
    lock.write_bytes((rules.baseline_digest(path) + "\n").encode())
    rc, out = _run_cli(root, "--root", ".", "--baseline", "backend/arch_baseline.json")
    assert rc != 0, f"缺规则键应失败，实得 rc={rc}\n{out}"
    assert "ARCH001" in out, f"报错应提到缺失的 ARCH001\n{out}"


def t_cli_missing_lock_fails_in_ci() -> None:
    """CI 里 lock 缺失必须失败。

    旧实现会自动生成 lock 并放行 —— 那样"删 lock + 改基线"就能绕过指纹锁。
    """
    root = _gate_repo()
    lock = root / "backend" / ("arch_baseline.json" + rules.LOCK_SUFFIX)
    lock.unlink()
    rc, out = _run_cli(root, "--root", ".", "--baseline", "backend/arch_baseline.json")
    assert rc != 0, f"CI 中 lock 缺失应失败，实得 rc={rc}\n{out}"
    assert not lock.is_file(), "CI 中不应自动生成 lock"


def t_cli_tampered_baseline_fails() -> None:
    """手改基线数字必须被指纹锁拦下。"""
    import json

    root = _gate_repo()
    path = root / "backend" / "arch_baseline.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["counts"]["ARCH001"] = 5
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    rc, out = _run_cli(root, "--root", ".", "--baseline", "backend/arch_baseline.json")
    assert rc != 0, f"手改基线应失败，实得 rc={rc}\n{out}"
    assert "指纹" in out, f"报错应提到指纹不匹配\n{out}"


def t_cli_update_baseline_rejects_growth() -> None:
    """--update-baseline 遇到违规增长必须拒绝写入。"""
    root = _gate_repo()
    # 注入一条真实违规：api 横向依赖
    write(
        root,
        "backend/app/api/v1/probe.py",
        "from app.api.v1.runs import run_out\n\n\ndef use():\n    return run_out\n",
    )
    rc, out = _run_cli(
        root, "--root", ".", "--baseline", "backend/arch_baseline.json", "--update-baseline"
    )
    assert rc != 0, f"调大基线应被拒绝，实得 rc={rc}\n{out}"
    assert "拒绝" in out, f"应输出拒绝信息\n{out}"


def t_cli_baseline_uses_lf() -> None:
    """基线必须写成 LF。

    Windows 上 write_text 默认写 CRLF，会让 lock 的 sha256 随平台变化 ——
    同一份基线在本地和 Linux CI 指纹不同，指纹锁直接失效。
    """
    root = _gate_repo()
    (root / "backend" / "arch_baseline.json").unlink()
    (root / "backend" / ("arch_baseline.json" + rules.LOCK_SUFFIX)).unlink()
    rc, out = _run_cli(
        root, "--root", ".", "--baseline", "backend/arch_baseline.json", "--update-baseline"
    )
    assert rc == 0, f"首次生成基线应成功，实得 rc={rc}\n{out}"
    raw = (root / "backend" / "arch_baseline.json").read_bytes()
    assert b"\r\n" not in raw, "基线文件含 CRLF，指纹锁会跨平台失效"


def t_cli_baseline_key_order_stable() -> None:
    """基线键序必须按 RULES 声明顺序，不随 check 执行次序变化。"""
    import json

    root = _gate_repo()
    (root / "backend" / "arch_baseline.json").unlink()
    (root / "backend" / ("arch_baseline.json" + rules.LOCK_SUFFIX)).unlink()
    rc, out = _run_cli(
        root, "--root", ".", "--baseline", "backend/arch_baseline.json", "--update-baseline"
    )
    assert rc == 0, f"生成基线应成功，实得 rc={rc}\n{out}"
    data = json.loads((root / "backend" / "arch_baseline.json").read_text(encoding="utf-8"))
    keys = [k for k in data["counts"] if k != "suppressions"]
    assert keys == list(rules.RULES), f"键序应与 RULES 一致\n实际 {keys}\n应为 {list(rules.RULES)}"



    root = _fresh()
    report = rules.run_checks(root)
    base = {"counts": {rule: 0 for rule in rules.RULES}}
    problems = rules.compare_with_baseline(report, base)
    assert problems, "基线为 0 时应拦截一切违规"


def t_ratchet_blocks_third_copy() -> None:
    """棘轮必须拦住"复制成 3 份"：组数不变，但涉及函数数增加。

    这是最容易漏掉的假修复 —— 用组数计数会放过它。
    """
    root = _fresh()
    report = rules.run_checks(root)
    base_counts = dict(report.metrics)

    write(root, "backend/app/api/v1/helpers.py", LOADER)
    report2 = rules.run_checks(root)
    problems = rules.compare_with_baseline(report2, {"counts": base_counts})
    assert problems, (
        f"复制成 3 份未被拦截：ARCH005 {base_counts.get('ARCH005')} -> "
        f"{report2.metrics.get('ARCH005')}"
    )
    assert report2.metrics["ARCH005"] > base_counts["ARCH005"], "计数应按函数数增长"


def t_ratchet_allows_at_baseline() -> None:
    root = _fresh()
    report = rules.run_checks(root)
    base = {"counts": dict(report.metrics)}
    problems = rules.compare_with_baseline(report, base)
    assert not problems, f"等于基线时不应失败：{problems}"


def main() -> int:
    tests = [
        (name, fn)
        for name, fn in sorted(globals().items())
        if name.startswith("t_") and callable(fn)
    ]
    for name, fn in tests:
        check(name, fn)

    # 自检夹具用完即删，避免污染仓库（CI 上也无残留）
    _cleanup()

    # 自检用例数下限：把 t_ 改名或删掉用例会让自检"通过 0 / 0"并返回 0，
    # 那等于门禁被静默解除。宁可失败也不要假绿。
    # 当前 29 条：fail-closed 端到端新增 8 条，下限随之抬到 29。
    MIN_CASES = 29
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
    print("OK: 检查器自检全部通过")
    return 0


def _cleanup() -> None:
    import shutil

    for base in (
        Path(tempfile.gettempdir()) / "arch_gate_selftest",
        Path(__file__).resolve().parents[2] / ".arch_selftest_work",
    ):
        if base.is_dir():
            shutil.rmtree(base, ignore_errors=True)

if __name__ == "__main__":
    sys.exit(main())
