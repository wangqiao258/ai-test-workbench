from app.schemas.query import RequirementOut


def test_requirement_contract_keeps_operation_ids() -> None:
    """需求契约保留接口追溯。"""
    assert "operation_ids" in RequirementOut.model_fields


def test_requirement_contract_drops_document_stats() -> None:
    """文档级统计已移除，章节覆盖改由 sections 提供。"""
    assert "case_count" not in RequirementOut.model_fields
    assert "operation_count" not in RequirementOut.model_fields
    assert "last_status" not in RequirementOut.model_fields
    assert "last_run_at" not in RequirementOut.model_fields
