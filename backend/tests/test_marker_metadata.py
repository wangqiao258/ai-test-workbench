from app.services.specs import _extract_marker_metadata


def test_extract_marker_metadata_dedupes_and_ignores_other_marks() -> None:
    requirements, tags = _extract_marker_metadata(
        [
            "workbench:requirement:REQ-E2E-STOCK-02",
            "workbench:requirement:REQ-E2E-STOCK-02",
            "workbench:tag:订单",
            "workbench:tag:订单",
            "workbench:tag:回归",
            "slow",
            "workbench:requirement:",
        ]
    )
    assert requirements == ["REQ-E2E-STOCK-02"]
    assert tags == ["订单", "回归"]


def test_extract_marker_metadata_keeps_order_and_trims_values() -> None:
    requirements, tags = _extract_marker_metadata(
        [
            "workbench:tag: 回归 ",
            "workbench:requirement: REQ-1 ",
            "workbench:tag:订单",
            "workbench:requirement:REQ-2",
        ]
    )
    assert requirements == ["REQ-1", "REQ-2"]
    assert tags == ["回归", "订单"]


def test_extract_marker_metadata_ignores_empty_values() -> None:
    assert _extract_marker_metadata(["workbench:requirement:", "workbench:tag:", ""]) == (
        [],
        [],
    )
