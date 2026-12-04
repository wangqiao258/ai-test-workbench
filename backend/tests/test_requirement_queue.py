from datetime import datetime, timedelta, timezone
from uuid import uuid4

from app.schemas.query import RequirementQueueItem
from app.services.requirement_queue import _case_stats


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


def test_queue_item_keeps_size_fields() -> None:
    item = RequirementQueueItem(
        id="REQ",
        title="登录",
        priority="high",
        reason="未被用例覆盖",
        updated_at=datetime.now(timezone.utc),
        case_count=0,
        chars=3,
        lines=1,
        headings=1,
    )
    assert (item.chars, item.lines, item.headings) == (3, 1, 1)
