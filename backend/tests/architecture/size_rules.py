"""减法门禁：只盯"坏东西"的数量，不盯总行数。

与 arch_rules.py 的分工：
- arch_rules.py 管"结构是否正确"（分层、契约漂移、跨文件重复指纹）
- size_rules.py 管"熵是否在减少"（未使用导出、孤儿文件、超限文件/函数、未调用端点）

为什么不再统计总行数：
行数随产品增长。把总量设成"只降不升"的预算，等于让每个合法功能先删等量
代码来付费；在 AI 手里这个压力会直接变成压缩可读性——实测 backend/app
8666 行里有 1183 行是空行，删空行就能凭空腾出预算，而 README 与注释先被删掉。
所以改成盯"真值恒为 0 的量"：未使用导出 0、孤儿文件 0、超限文件 0、超限
函数 0、超长行 0。这些量合法开发不会增加，AI 留下的垃圾一定增加。

阈值与基线的分工（这是本门禁最重要的一条设计）：
- 阈值 CAPS 写在代码里：它是规则，改规则要过代码评审（CODEOWNERS）
- 基线 counts 写在 size_budget.json 里：它是债务，只能通过 --update-budget
  变更（带 sha256 指纹锁），调大需要审批（见 scripts/ci/budget_audit.py）
两者分开，是因为"手改阈值"和"手改基线"是两条不同的绕过路径：前者落在代码
diff 上藏不住，后者有指纹锁。

用法（仓库根目录）：
    python backend/tests/architecture/size_rules.py --root . --budget backend/size_budget.json
    python backend/tests/architecture/size_rules.py --root . --budget backend/size_budget.json --json
    python backend/tests/architecture/size_rules.py --root . --budget backend/size_budget.json --update-budget
    python backend/tests/architecture/size_rules.py --root . --budget backend/size_budget.json \
        --update-budget --reason "把遗留 XML 导出函数复活，PR #123 已批"

退出码：0 通过 / 1 不通过（含统计失败——失败关闭，不静默放行）。
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import re
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

# 预算文件的 schema 版本。v1 是"总行数预算"，v2 是"坏东西计数"。
# 版本不符必须报错而不是按缺项处理：否则旧文件会被当成"所有计数项都缺失"，
# 提示语会指向错误的修法。
BUDGET_VERSION = 2
LOCK_SUFFIX = ".lock"

# 阈值属于规则，写在代码里。改它 = 改规则 = 代码评审。
CAPS = {
    "file_lines_py": 600,
    "file_lines_ts": 800,
    "file_lines_css": 900,
    "function_statements": 60,
    "line_length": 160,
}

# 计数项：全部是"真值恒为 0"的坏东西，方向只降。
COUNT_KEYS: dict[str, tuple[str, str]] = {
    "unused_exports": ("SIZE022", "未被任何模块引用的公开导出"),
    "orphan_files": ("SIZE023", "没有任何模块 import 的非入口模块"),
    "unused_v1_endpoints": ("SIZE010", "/api/v1 端点前端无人调用且不在豁免清单"),
    "files_over_cap": ("SIZE020", "超过单文件行数上限的文件"),
    "functions_over_cap": ("SIZE021", "超过单函数语句上限的函数"),
    "long_lines": ("SIZE024", "超过行宽上限的源码行"),
}

# 下限项：测试只允许增加，方向相反。删测试不能算作"减熵"。
FLOOR_KEYS: dict[str, str] = {
    "test_files": "SIZE008",
    "test_functions": "SIZE009",
}

_ROUTE_METHODS = {"get", "post", "put", "patch", "delete", "head", "options"}

# 入口模块：不参与孤儿判定（没有模块会 import 它们）。
_ENTRY_MODULES = {"app.main", "app"}

# 这些行不按"超长行"计：SVG path data 与 data URI 无法换行，
# 与旧实现（frontend/scripts/measure-formatted-loc.mjs）的豁免规则保持一致。
_PATH_DATA_RE = re.compile(r'^<path d="[^"]+"\s*/?>$')

# 前端取数调用：任何"第一个实参是以 / 开头的字符串字面量"的调用都算。
# 旧实现硬编码了 request|fetchJson|fetchAllPages|download 四个名字，
# 新增一层取数封装就会让全站端点变成"无人调用"——那是误报的直接来源。
# 泛型参数用 [^()]* 而不是 [^<>()]*：`fetchJson<Page<BackendFinding>>(...)`
# 里嵌套了尖括号，按"不许出现尖括号"写会漏掉整条调用，端点被误判成无人调用。
_CALL_RE = re.compile(r"[\w$.]+\s*(?:<[^()]*>)?\s*\(\s*[`'\"](/[^`'\"]*)[`'\"]")

_SKIP_DIRS = {
    ".venv",
    "venv",
    "__pycache__",
    "node_modules",
    "alembic",
    ".git",
    "dist",
    "build",
}


class MeasureError(RuntimeError):
    """统计本身跑不起来。门禁必须失败关闭，不能回退成"看起来没超标"。"""


# ---------------------------------------------------------------- 基础工具


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def _walk(root: Path, suffixes: tuple[str, ...]):
    if not root.is_dir():
        return
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix not in suffixes:
            continue
        if set(path.parts) & _SKIP_DIRS:
            continue
        yield path


def _count_lines(path: Path) -> int:
    return len(_read(path).splitlines())


def _parse(path: Path) -> ast.Module:
    try:
        return ast.parse(_read(path))
    except SyntaxError as exc:
        raise MeasureError(f"无法解析 {path}: {exc}") from exc


def _locate(root: Path) -> tuple[Path, Path]:
    """定位 (backend, frontend)。root 可以是仓库根，也可以是 backend 根。"""
    if (root / "backend" / "app").is_dir():
        return root / "backend", root / "frontend"
    if (root / "app").is_dir():
        return root, root.parent / "frontend"
    return root / "backend", root / "frontend"


# ---------------------------------------------------------------- 端点采集


@dataclass
class Endpoint:
    method: str
    path: str
    func: str
    file: str
    line: int


def _router_prefix(tree: ast.Module) -> str:
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            if not (isinstance(target, ast.Name) and target.id == "router"):
                continue
            if isinstance(node.value, ast.Call):
                for kw in node.value.keywords:
                    if kw.arg == "prefix" and isinstance(kw.value, ast.Constant):
                        return str(kw.value.value)
    return ""


def _route_method(deco: ast.AST) -> str | None:
    if not isinstance(deco, ast.Call):
        return None
    func = deco.func
    if not (isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name)):
        return None
    if func.value.id != "router":
        return None
    return func.attr.upper()


def collect_endpoints(backend: Path, sub: str) -> list[Endpoint]:
    out: list[Endpoint] = []
    base = backend / sub
    if not base.is_dir():
        return out
    for path in sorted(base.rglob("*.py")):
        tree = _parse(path)
        prefix = _router_prefix(tree)
        rel = path.relative_to(backend).as_posix()
        for node in tree.body:
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for deco in node.decorator_list:
                method = _route_method(deco)
                if method is None:
                    continue
                route = ""
                if deco.args and isinstance(deco.args[0], ast.Constant):
                    route = str(deco.args[0].value)
                out.append(Endpoint(method, prefix + route, node.name, rel, node.lineno))
    return out


def normalize_path(path: str) -> str:
    """把前端模板串与后端路由模板统一成同一形状。

    /projects/${id}/runs  ->  /projects/*/runs
    /projects/{id}/runs   ->  /projects/*/runs
    /projects/*/runs?x=1  ->  /projects/*/runs
    """
    path = re.sub(r"\$\{[^}]*\}", "*", path)
    path = re.sub(r"\{[^}]+\}", "*", path)
    return path.split("?")[0].rstrip("/")


def frontend_paths(frontend: Path) -> set[str]:
    out: set[str] = set()
    for path in _walk(frontend / "src", (".ts", ".tsx")):
        for raw in _CALL_RE.findall(_read(path)):
            out.add(normalize_path(raw))
    return out


def unused_endpoints(data: dict, allow: set[str]) -> tuple[list[Endpoint], list[str]]:
    """返回 (无人调用的端点, 已失效的允许清单条目)。

    只看 /api/v1：ingest 面是给 AI agent 的外部契约，前端本就不该调用。
    """
    used = data["frontend_paths"]
    unused: list[Endpoint] = []
    alive: set[str] = set()
    for ep in data["v1"]:
        key = normalize_path(ep.path)
        alive.add(key)
        if key in used or key in allow:
            continue
        unused.append(ep)
    return unused, sorted(allow - alive)


# ---------------------------------------------------------------- 模块图


def _module_name(backend: Path, path: Path) -> str:
    rel = path.relative_to(backend).with_suffix("")
    parts = list(rel.parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _resolve_imports(tree: ast.Module, module: str) -> set[str]:
    """把 import 解析成绝对模块名（含相对导入与 `from pkg import sub`）。"""
    package = module.split(".")[:-1]
    out: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = package
                for _ in range(node.level - 1):
                    base = base[:-1]
                target = ".".join([*base, node.module]) if node.module else ".".join(base)
            else:
                target = node.module or ""
            if not target:
                continue
            out.add(target)
            # `from app.services import items` 里的 items 可能是子模块
            for alias in node.names:
                out.add(f"{target}.{alias.name}")
    return out


def import_graph(backend: Path) -> dict[str, set[str]]:
    """模块 -> 引用它的模块集合。"""
    app = backend / "app"
    modules = {_module_name(backend, path): path for path in _walk(app, (".py",))}
    importers: dict[str, set[str]] = {name: set() for name in modules}

    # 消费者不止 app/：tests 与 scripts 也算"有人在用"。
    # 把测试排除会让门禁逼人删掉"只有测试在用"的代码，与 SIZE008/009 互相打脸。
    for path in _walk(backend, (".py",)):
        module = _module_name(backend, path) if str(path).startswith(str(app)) else path.as_posix()
        tree = _parse(path)
        for target in _resolve_imports(tree, module):
            for name in modules:
                if name == module:
                    continue
                if target == name or target.startswith(name + "."):
                    importers[name].add(module)
    return importers


def orphan_modules(backend: Path) -> list[str]:
    app = backend / "app"
    modules = {_module_name(backend, path): path for path in _walk(app, (".py",))}
    importers = import_graph(backend)
    out = []
    for name in sorted(modules):
        if name in _ENTRY_MODULES or modules[name].name == "__init__.py":
            continue
        if not importers[name]:
            out.append(name)
    return out


# ---------------------------------------------------------------- 未使用导出


def _identifiers(path: Path) -> set[str]:
    """文件里出现过的所有标识符。

    粗口径：Name / Attribute / 纯标识符字符串（`__all__`、SQLAlchemy
    relationship("Asset")、FastAPI 字符串注解都会被算进来）。宁漏报不误报：
    漏报只是少一条清理线索，误报会让人删掉在用的代码。
    """
    out: set[str] = set()
    for node in ast.walk(_parse(path)):
        if isinstance(node, ast.Name):
            out.add(node.id)
        elif isinstance(node, ast.Attribute):
            out.add(node.attr)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            text = node.value
            if text.isidentifier():
                out.add(text)
    return out


def _is_registered(node: ast.AST) -> bool:
    """由装饰器注册的函数不会被具名引用（路由、异常处理器）。

    只认 @router.get(...) / @app.post(...) 这类，避免把
    @functools.lru_cache 误判成注册。
    """
    for deco in getattr(node, "decorator_list", []):
        if isinstance(deco, ast.Call) and isinstance(deco.func, ast.Attribute):
            if deco.func.attr in _ROUTE_METHODS:
                return True
    return False


def unused_exports(backend: Path) -> list[str]:
    app = backend / "app"
    modules = {_module_name(backend, path): path for path in _walk(app, (".py",))}
    # 同一模块内部的引用也算"已使用"：基类、同文件辅助函数都属这一类。
    # 代价是"只被另一个死函数引用"的死代码会漏报，v1 接受。
    all_idents = [_identifiers(path) for path in _walk(backend, (".py",))]

    out = []
    for name in sorted(modules):
        path = modules[name]
        for node in _parse(path).body:
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            if node.name.startswith("_") or _is_registered(node):
                continue
            if any(node.name in idents for idents in all_idents):
                continue
            out.append(f"{name}:{node.name}:{node.lineno}")
    return out


# ---------------------------------------------------------------- 体量上限


def _statement_count(node: ast.AST) -> int:
    return sum(1 for child in ast.walk(node) if isinstance(child, ast.stmt))


def files_over_cap(backend: Path, frontend: Path) -> list[dict]:
    over: list[dict] = []
    groups = (
        (backend / "app", (".py",), CAPS["file_lines_py"]),
        (frontend / "src", (".ts", ".tsx"), CAPS["file_lines_ts"]),
        (frontend / "src", (".css",), CAPS["file_lines_css"]),
    )
    for base, suffixes, cap in groups:
        for path in _walk(base, suffixes):
            lines = _count_lines(path)
            if lines > cap:
                over.append({"path": path.as_posix(), "lines": lines, "cap": cap})
    over.sort(key=lambda item: -item["lines"])
    return over


def functions_over_cap(backend: Path) -> list[dict]:
    over: list[dict] = []
    for path in _walk(backend / "app", (".py",)):
        for node in ast.walk(_parse(path)):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            statements = _statement_count(node)
            if statements > CAPS["function_statements"]:
                over.append(
                    {
                        "path": path.as_posix(),
                        "line": node.lineno,
                        "name": node.name,
                        "statements": statements,
                        "cap": CAPS["function_statements"],
                    }
                )
    over.sort(key=lambda item: -item["statements"])
    return over


def _long_line_ignored(line: str) -> bool:
    trimmed = line.strip()
    if _PATH_DATA_RE.match(trimmed):
        return True
    return "data:image/svg+xml" in trimmed


def long_lines(frontend: Path) -> list[dict]:
    out: list[dict] = []
    for path in _walk(frontend / "src", (".ts", ".tsx", ".css")):
        for index, line in enumerate(_read(path).splitlines(), 1):
            if len(line) <= CAPS["line_length"] or _long_line_ignored(line):
                continue
            out.append(
                {
                    "path": path.as_posix(),
                    "line": index,
                    "length": len(line),
                    "cap": CAPS["line_length"],
                }
            )
    out.sort(key=lambda item: -item["length"])
    return out


def _test_scale(backend: Path) -> tuple[int, int]:
    files = list((backend / "tests").rglob("test_*.py"))
    functions = 0
    for path in files:
        functions += len(re.findall(r"^\s*(?:async\s+)?def test_", _read(path), re.M))
    return len(files), functions


# ---------------------------------------------------------------- 测量


def measure(root: Path) -> dict:
    backend, frontend = _locate(root)
    if not (backend / "app").is_dir():
        raise MeasureError(f"未找到 {backend / 'app'}，无法统计")

    v1 = collect_endpoints(backend, "app/api/v1")
    # ingest 面不参与"未调用端点"判定，这里只为输出统计留个数
    ingest = collect_endpoints(backend, "app/api/ingest")
    test_files, test_functions = _test_scale(backend)
    paths = frontend_paths(frontend)

    # 每项只算一次：这些函数会重复解析全部源码文件，重复调用会让门禁从
    # 亚秒级变成几秒级，而 pre-commit 每个提交都跑一次。
    details = {
        "unused_exports": unused_exports(backend),
        "orphan_files": orphan_modules(backend),
        "files_over_cap": files_over_cap(backend, frontend),
        "functions_over_cap": functions_over_cap(backend),
        "long_lines": long_lines(frontend),
    }
    unused_v1, _ = unused_endpoints({"v1": v1, "frontend_paths": paths}, set())

    return {
        "counts": {
            "unused_exports": len(details["unused_exports"]),
            "orphan_files": len(details["orphan_files"]),
            "unused_v1_endpoints": len(unused_v1),
            "files_over_cap": len(details["files_over_cap"]),
            "functions_over_cap": len(details["functions_over_cap"]),
            "long_lines": len(details["long_lines"]),
        },
        "floors": {
            "test_files": test_files,
            "test_functions": test_functions,
        },
        "v1": v1,
        "ingest": ingest,
        "frontend_paths": paths,
        "details": details,
    }


# ---------------------------------------------------------------- 判定


@dataclass
class Problem:
    rule: str
    message: str
    hint: str = ""


def compare_with_budget(data: dict, budget: dict) -> list[Problem]:
    problems: list[Problem] = []
    counts = data["counts"]
    floors = data["floors"]

    if not budget:
        return [
            Problem(
                "SIZE014",
                "未找到 size_budget.json，体量门禁无约束",
                "请先生成预算：python tests/architecture/size_rules.py --update-budget",
            )
        ]

    version = budget.get("version")
    if version != BUDGET_VERSION:
        return [
            Problem(
                "SIZE014",
                f"预算 schema 版本不符：文件是 {version}，门禁要求 {BUDGET_VERSION}",
                "v1 是总行数预算，已废弃。执行 --update-budget 迁移到 v2（会把"
                "当前坏东西计数写成基线，之后只允许下降）。",
            )
        ]

    base_counts = budget.get("counts", {})
    base_floors = budget.get("floors", {})

    # 缺项 = 放弃该项约束（删掉一个键就能绕过门禁），必须报错。
    for key, (rule, label) in COUNT_KEYS.items():
        if key not in base_counts:
            problems.append(
                Problem(
                    "SIZE014",
                    f"预算文件缺少计数项：{key}（{label}）",
                    "删掉预算项等于放弃该项约束。请执行 --update-budget 补齐。",
                )
            )
            continue
        actual = counts.get(key, 0)
        baseline = base_counts[key]
        if actual > baseline:
            problems.append(
                Problem(
                    rule,
                    f"{label}增加：{actual} > 基线 {baseline}（多了 {actual - baseline}）",
                    "坏东西只允许减少。确实需要放宽就走 --update-budget --reason 并申请审批。",
                )
            )

    for key, rule in FLOOR_KEYS.items():
        if key not in base_floors:
            problems.append(
                Problem(
                    "SIZE014",
                    f"预算文件缺少下限项：{key}",
                    "测试规模只允许增加。请执行 --update-budget 补齐。",
                )
            )
            continue
        actual = floors.get(key, 0)
        floor = base_floors[key]
        if actual < floor:
            problems.append(
                Problem(
                    rule,
                    f"{key} {actual} < 下限 {floor}（少了 {floor - actual}）",
                    "测试只允许增加。删测试不能算作代码减量。",
                )
            )

    allow = set(budget.get("unused_endpoints", []))
    unused, stale = unused_endpoints(data, allow)
    for ep in unused:
        problems.append(
            Problem(
                "SIZE010",
                f"端点无人调用：{ep.method} {ep.path}（{ep.file}:{ep.line} {ep.func}）",
                "前端未引用。若供外部/AI 调用，走 --update-budget 把它写进 unused_endpoints。",
            )
        )
    for key in stale:
        problems.append(
            Problem(
                "SIZE011",
                f"允许清单条目已失效：{key}",
                "该端点已不存在，请从 unused_endpoints 中删除这一行。",
            )
        )
    return problems


# ---------------------------------------------------------------- 预算文件


def load_budget(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        return json.loads(_read(path))
    except json.JSONDecodeError:
        return {}


def budget_digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def budget_lock_problem(path: Path) -> Problem | None:
    """指纹锁：防手改基线。

    这与"审批"是两条独立的防线：审批管"允许不允许放宽"，指纹锁管
    "有没有绕过流程直接改数字"。裁掉任何一个，另一个都能被绕。
    """
    if not path.is_file():
        return None
    lock_path = path.with_name(path.name + LOCK_SUFFIX)
    if not lock_path.is_file():
        return Problem(
            "SIZE015",
            f"预算指纹文件不存在：{lock_path.name}",
            "重新执行 --update-budget 生成指纹并提交",
        )
    if lock_path.read_text(encoding="utf-8").strip() != budget_digest(path):
        return Problem(
            "SIZE015",
            "预算文件已被手工修改",
            "预算只能通过 --update-budget 变更（会同步刷新指纹）",
        )
    return None


def write_budget(path: Path, payload: dict) -> None:
    path.write_bytes((json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    lock_path = path.with_name(path.name + LOCK_SUFFIX)
    lock_path.write_bytes((budget_digest(path) + "\n").encode("utf-8"))


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _print_slack(counts: dict, base_counts: dict) -> None:
    """基线比实测宽松时提醒收紧。

    这段逻辑放在脚本里，而不是 workflow 的 shell + heredoc 里：
    那种写法本地复现不了（temp 路径、缩进、换行都容易出事），
    只能靠 CI 验证的提示，迟早会静默失效——那本身就是"门禁被削弱"。
    """
    slack = {
        key: base_counts[key] - value
        for key, value in counts.items()
        if key in base_counts and base_counts[key] > value
    }
    if not slack:
        print("\n基线与实测一致。")
        return
    print("\n以下基线已偏松，可在本次提交中收紧：")
    for key, gap in sorted(slack.items(), key=lambda item: -item[1]):
        rule, label = COUNT_KEYS[key]
        print(f"  {rule} {label}: 实测 {counts[key]}，基线 {base_counts[key]}（余量 {gap}）")
    print(
        "\n收紧方式：python backend/tests/architecture/size_rules.py "
        "--root . --budget backend/size_budget.json --update-budget"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="减法门禁：坏东西计数只允许下降")
    parser.add_argument("--root", default=".")
    parser.add_argument("--budget", default="backend/size_budget.json")
    parser.add_argument("--update-budget", action="store_true")
    parser.add_argument("--reason", default="", help="放宽基线时的理由，写入 exceptions")
    parser.add_argument(
        "--hint",
        action="store_true",
        help="检查通过后，列出已偏松的基线项（CI 里用来提醒收紧）",
    )
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    budget_path = Path(args.budget)
    if not budget_path.is_absolute():
        budget_path = root / budget_path

    try:
        data = measure(root)
    except MeasureError as exc:
        problem = Problem(
            "SIZE017",
            str(exc),
            "门禁自身没跑起来，与'超标'是两回事。修好统计再重跑。",
        )
        if args.json:
            payload = {
                "counts": {},
                "floors": {},
                "budget": {},
                "problems": [problem.__dict__],
            }
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print(f"  [{problem.rule}] {problem.message}")
            print(f"         {problem.hint}")
        return 1

    counts = data["counts"]
    floors = data["floors"]

    if args.update_budget:
        # CI 里不允许生成/刷新基线：否则"删掉 size_budget.json 再 --update-budget"
        # 就能把任意体量洗白（旧基线为空 -> 无对比基准 -> 直接写入新数字）。
        if os.environ.get("CI") or os.environ.get("GITHUB_ACTIONS"):
            print("拒绝写入：CI 环境不允许变更基线。")
            print("基线变更必须在本地执行 --update-budget 并提交 diff 供 review。")
            return 1

        old = load_budget(budget_path)
        first_time = not budget_path.is_file()
        old_counts = old.get("counts", {})
        old_floors = old.get("floors", {})
        old_version = old.get("version")

        raised = {}
        lowered = {}
        for key in COUNT_KEYS:
            if key not in old_counts:
                continue  # 新增计数项（门禁升级 / v1 迁移）不算放宽
            before, after = old_counts[key], counts[key]
            if after < before:
                lowered[key] = (before, after)
            elif after > before:
                raised[key] = (before, after)

        shrunk_floors = {
            key: (old_floors[key], floors[key])
            for key in FLOOR_KEYS
            if key in old_floors and floors[key] < old_floors[key]
        }

        if shrunk_floors:
            print("拒绝写入：以下测试规模被缩小。测试只允许增加。")
            for key, (before, after) in sorted(shrunk_floors.items()):
                print(f"  {FLOOR_KEYS[key]} {key}: {before} -> {after}")
            return 1

        # 基线调大不是禁止，而是"必须说明理由 + 过审批"。
        # 硬拒绝会把合法功能逼成"删等量代码付费"，那正是本门禁要消灭的行为。
        if raised and not args.reason.strip():
            print("拒绝写入：以下坏东西计数被调大，需要 --reason 说明理由。")
            for key, (before, after) in sorted(raised.items()):
                rule, label = COUNT_KEYS[key]
                print(f"  {rule} {label}: {before} -> {after}")
            print("\n调大基线会在 budget-audit 里要求 code owner 审批；无理由的一律拒绝。")
            return 1

        exceptions = list(old.get("exceptions", [])) if old_version == BUDGET_VERSION else []
        for key, (before, after) in sorted(raised.items()):
            rule, label = COUNT_KEYS[key]
            exceptions.append(
                {
                    "rule": rule,
                    "metric": key,
                    "label": label,
                    "before": before,
                    "after": after,
                    "reason": args.reason.strip(),
                    "at": _now(),
                }
            )

        # 白名单只允许收缩：沿用旧条目、剔除已失效的。
        # 自动把当前所有未调用端点写进白名单，等于一次操作吞掉全部 SIZE010 告警。
        old_allow = set(old.get("unused_endpoints", []))
        _, stale_now = unused_endpoints(data, old_allow)
        kept_allow = sorted(old_allow - set(stale_now))

        payload = {
            "version": BUDGET_VERSION,
            "note": "坏东西计数只允许下降；调大需 --reason 并通过 budget-audit 审批。",
            "counts": counts,
            "floors": floors,
            "unused_endpoints": kept_allow,
            "exceptions": exceptions,
        }
        write_budget(budget_path, payload)

        if first_time:
            print(f"baseline written -> {budget_path}")
        elif raised:
            print(f"baseline raised with {len(raised)} exception(s) -> {budget_path}")
            print("记得在 PR 里说明理由，budget-audit 会校验 code owner 审批。")
        elif lowered:
            print(f"baseline tightened ({len(lowered)} item(s) down) -> {budget_path}")
        else:
            print(f"baseline unchanged -> {budget_path}")
        return 0

    budget = load_budget(budget_path)
    problems = compare_with_budget(data, budget)
    lock_problem = budget_lock_problem(budget_path)
    if lock_problem is not None:
        problems.append(lock_problem)

    if args.json:
        print(
            json.dumps(
                {
                    "counts": counts,
                    "floors": floors,
                    "budget": {"counts": budget.get("counts", {}), "floors": budget.get("floors", {})},
                    "details": data["details"],
                    "problems": [p.__dict__ for p in problems],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 1 if problems else 0

    print("== 熵预算（坏东西越少越好）==")
    base_counts = budget.get("counts", {})
    for key, (rule, label) in COUNT_KEYS.items():
        actual = counts.get(key, 0)
        baseline = base_counts.get(key)
        if baseline is None:
            print(f"  {rule} {label:<28} {actual:>4}  （未设基线）")
            continue
        delta = actual - baseline
        mark = "" if delta <= 0 else f"  ↑ 增加 {delta}"
        if delta < 0:
            mark = f"  ↓ 已减 {-delta}"
        print(f"  {rule} {label:<28} {actual:>4}  (基线 {baseline}){mark}")

    print("\n== 测试规模下限 ==")
    base_floors = budget.get("floors", {})
    for key, rule in FLOOR_KEYS.items():
        actual = floors.get(key, 0)
        floor = base_floors.get(key)
        if floor is None:
            print(f"  {rule} {key:<28} {actual:>4}  （未设下限）")
            continue
        delta = actual - floor
        mark = "" if delta >= 0 else f"  ↓ 少了 {-delta}  ← 测试不允许减少"
        if delta > 0:
            mark = f"  ↑ 增加 {delta}"
        print(f"  {rule} {key:<28} {actual:>4}  (下限 {floor}){mark}")

    if problems:
        print("\n== 减法门禁失败 ==")
        for item in problems:
            print(f"  [{item.rule}] {item.message}")
            if item.hint:
                print(f"         {item.hint}")
        print("\n明细（按数量取前几项）：")
        for key, items in data["details"].items():
            if not items:
                continue
            print(f"  {key}:")
            for entry in items[:5]:
                print(f"    - {entry}")
        return 1

    print("\nOK: 坏东西没有增加")
    if args.hint:
        _print_slack(counts, base_counts)
    return 0


if __name__ == "__main__":
    sys.exit(main())
