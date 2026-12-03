from datetime import datetime, timedelta, timezone
from uuid import uuid4

from app.services.requirement_queue import _case_stats, _preview


class _Rows:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows


class _DB:
    def __init__(self, rows):
        self._rows = rows

    def execute(self, _):
        return _Rows(self._rows)


def test_case_stats_dedupes_path_variants_and_ignores_archived() -> None:
    now = datetime.now(timezone.utc)
    rows = [
        ("REQ-1", "passed", now, "specs/a.yaml", "A", None, "specs/a.yaml::A"),
        (
            "REQ-1",
            "failed",
            now - timedelta(minutes=1),
            "storage/specs/p/a.yaml",
            "A",
            None,
            "storage/specs/p/a.yaml::A",
        ),
        (
            "REQ-1",
            "error",
            now,
            "specs/a.yaml",
            "A",
            now,
            "specs/a.yaml::A-archived",
        ),
    ]

    stats = _case_stats(_DB(rows), uuid4())

    assert stats["REQ-1"]["count"] == 1
    assert stats["REQ-1"]["worst"] == "failed"
    assert stats["REQ-1"]["last"] == now


def test_preview_keeps_markdown_headings() -> None:
    preview = _preview("# 登录\n\n正文内容\n\n## 验收标准\n- 可以登录")
    assert "# 登录" in preview and "## 验收标准" in preview
    assert "正文内容" not in preview
