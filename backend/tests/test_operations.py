from app.db.models.asset import Operation
from app.services.operations import compile_path
from app.services.review import match_operation_id


def test_compile_path_matches_static_path() -> None:
    pattern = compile_path("/v1/orders")
    assert pattern.fullmatch("/v1/orders")
    assert not pattern.fullmatch("/v1/orders/123")


def test_compile_path_matches_placeholder_segment() -> None:
    pattern = compile_path("/v1/orders/{orderId}")
    assert pattern.fullmatch("/v1/orders/ORD-1")
    assert not pattern.fullmatch("/v1/orders/ORD-1/items")


def test_compile_path_escapes_regex_characters() -> None:
    pattern = compile_path("/v1/orders/{orderId}/items.json")
    assert pattern.fullmatch("/v1/orders/ORD-1/items.json")
    assert not pattern.fullmatch("/v1/orders/ORD-1/itemsxjson")


def test_match_operation_id_prefers_static_path() -> None:
    operations = [
        Operation(external_id="get_user", method="GET", path="/users/{id}"),
        Operation(external_id="get_me", method="GET", path="/users/me"),
    ]
    assert match_operation_id(operations, "GET", "/users/me") == "get_me"
    assert match_operation_id(operations, "GET", "/users/42") == "get_user"


def test_match_operation_id_rejects_ambiguous_templates() -> None:
    operations = [
        Operation(external_id="by_id", method="GET", path="/users/{id}"),
        Operation(external_id="by_name", method="GET", path="/users/{name}"),
    ]
    assert match_operation_id(operations, "GET", "/users/42") is None
