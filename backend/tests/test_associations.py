from app.schemas.query import RequirementOperationOut


def test_requirement_operation_contract_drops_confidence() -> None:
    assert "confidence" not in RequirementOperationOut.model_fields
