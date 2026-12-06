"""场景覆盖矩阵的真相来源：只有 declared marker 才能让格子变绿。"""

from datetime import timedelta

from app.core.time import utcnow
from app.services.asset_views import aggregate_cells
from app.services.requirement_doc import RequirementDoc, ScenarioCompiler

CONTENT = "# 我的课程\n## 我的课程\n1、已登录时，我的课程展示筛选区和课程列表，按标签筛选。\n"


def _section() -> tuple[list, str]:
    doc = RequirementDoc(CONTENT)
    node = doc.leaves()[0]
    drafts = ScenarioCompiler.compile(node.key, node.title, doc.section_text(node), "business")
    return drafts, doc.section_hash(node)


def _row(nodeid: str, name: str, tags: list[str], current_hash: str,
         framework: str = "pytest") -> tuple:
    """(section_key, section_hash, case_id, nodeid, name, tags, status, last_run_at, framework)"""
    return ("sec", current_hash, nodeid, nodeid, name, tags, "passed",
            utcnow() + timedelta(hours=1), framework)


def test_inferred_case_never_counts_as_verified() -> None:
    """没有 scenarios 声明的用例只能算推断提示，不能把格子刷成 verified。"""
    drafts, section_hash = _section()
    rows = [_row("a.py::test_x", "随便叫个名字", ["whatever"], section_hash)]
    cells = aggregate_cells(
        drafts, rows, {}, section_hash, utcnow() - timedelta(days=1)
    )

    for counts, _hints in cells:
        for bucket in counts.values():
            assert bucket["total"] == 0
            assert bucket["verified"] == 0
    hinted = [n for _counts, hints in cells for nodeids in hints.values() for n in nodeids]
    assert hinted == ["a.py::test_x"]


def test_declared_case_counts_for_its_cell() -> None:
    """显式声明过的用例才计入对应格子（且必须落到声明的那个手段）。"""
    drafts, section_hash = _section()
    scenario_key = drafts[0].key
    rows = [_row("a.py::test_ui", "任意名字", ["x"], section_hash)]
    declared = {"a.py::test_ui": [(scenario_key, "ui", "visible")]}

    counts, hints = aggregate_cells(
        drafts, rows, declared, section_hash, utcnow() - timedelta(days=1)
    )[0]
    assert counts["ui"]["total"] == 1
    assert counts["ui"]["verified"] == 1
    assert counts["ui"]["cases"] == ["a.py::test_ui"]
    assert counts["ui"]["variants"] == ["visible"]
    assert not hints


def test_same_variant_twice_counts_once_per_variant() -> None:
    """同变体重复声明时只记一个变体，但用例条数照实统计（供上限校验用）。"""
    drafts, section_hash = _section()
    scenario_key = drafts[0].key
    rows = [
        _row("a.py::test_ui_1", "名字一", ["x"], section_hash),
        _row("a.py::test_ui_2", "名字二", ["x"], section_hash),
    ]
    declared = {
        "a.py::test_ui_1": [(scenario_key, "ui", "visible")],
        "a.py::test_ui_2": [(scenario_key, "ui", "visible")],
    }
    counts, _hints = aggregate_cells(
        drafts, rows, declared, section_hash, utcnow() - timedelta(days=1)
    )[0]
    assert counts["ui"]["total"] == 2
    assert counts["ui"]["variants"] == ["visible"]


def test_ui_framework_is_inferred_as_ui() -> None:
    """UI 框架跑出来的用例应推断为 ui，而不是兜底 contract。"""
    drafts, section_hash = _section()
    rows = [_row("ui/run.cjs::render", "foo", ["bar"], section_hash,
                 framework="miniprogram-automator")]

    inferred = aggregate_cells(
        drafts, rows, {}, section_hash, utcnow() - timedelta(days=1)
    )[0][1]
    assert inferred.get("ui") == ["ui/run.cjs::render"]
    assert "contract" not in inferred


def test_ui_tag_is_inferred_as_ui() -> None:
    """tag=ui 也应判为 ui；但不能被 build/guide 这类英文词误伤。"""
    drafts, section_hash = _section()
    rows = [_row("a.py::test_t", "无关键词", ["ui"], section_hash)]
    inferred = aggregate_cells(
        drafts, rows, {}, section_hash, utcnow() - timedelta(days=1)
    )[0][1]
    assert inferred.get("ui") == ["a.py::test_t"]

    rows = [_row("a.py::test_b", "无关键词", ["build"], section_hash)]
    inferred = aggregate_cells(
        drafts, rows, {}, section_hash, utcnow() - timedelta(days=1)
    )[0][1]
    assert "ui" not in inferred
