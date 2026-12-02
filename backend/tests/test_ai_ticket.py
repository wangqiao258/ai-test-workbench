from app.core.deps import _ticket_distance


def test_ticket_distance_counts_single_edits() -> None:
    """容错查找依赖编辑距离：替换/删除/插入各算 1，跨越两位算 2。"""
    assert _ticket_distance("abcdef", "abcdef") == 0
    assert _ticket_distance("abcdef", "abcdeg") == 1
    assert _ticket_distance("abcdef", "abcde") == 1
    assert _ticket_distance("abcdef", "abXdeY") == 2
    assert _ticket_distance("", "abc") == 3
