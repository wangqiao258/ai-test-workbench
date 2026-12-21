"""动作详情：从平台 OpenAPI 自动生成，不手写接口说明。"""

from typing import Any, Literal

from fastapi import APIRouter, Depends, Request

from app.core.agent_actions import ACTIONS, SCOPE_ANY
from app.core.deps import TokenContext, get_token_context
from app.core.errors import ApiError

router = APIRouter(prefix="/actions", tags=["ingest"])


def _resolve(node: Any, components: dict, seen: frozenset[str] = frozenset()) -> Any:
    if isinstance(node, list):
        return [_resolve(item, components, seen) for item in node]
    if not isinstance(node, dict):
        return node
    ref = node.get("$ref")
    if isinstance(ref, str) and ref.startswith("#/components/"):
        if ref in seen:
            return {"$ref": ref}
        target: Any = components
        for part in ref.removeprefix("#/components/").split("/"):
            key = part.replace("~1", "/").replace("~0", "~")
            target = target.get(key, {}) if isinstance(target, dict) else {}
        resolved = _resolve(target, components, seen | {ref})
        extra = {
            key: _resolve(value, components, seen)
            for key, value in node.items()
            if key != "$ref"
        }
        if extra and isinstance(resolved, dict):
            return {**resolved, **extra}
        return resolved
    return {key: _resolve(value, components, seen) for key, value in node.items()}


def _request_example(operation: dict) -> Any:
    for media in ((operation.get("requestBody") or {}).get("content") or {}).values():
        schema = media.get("schema") or {}
        for value in (media.get("example"), schema.get("example"),
                      *((schema.get("examples") or [])[:1])):
            if value is not None:
                return value
    return None


def _fields(schema: dict, prefix: str = "", depth: int = 0) -> list[dict[str, Any]]:
    if depth > 1 or not isinstance(schema, dict):
        return []
    required = set(schema.get("required") or [])
    fields: list[dict[str, Any]] = []
    for name, item in (schema.get("properties") or {}).items():
        path = f"{prefix}.{name}" if prefix else name
        field = {"name": path, "type": item.get("type") or "object", "required": name in required}
        if item.get("description"):
            field["description"] = item["description"]
        if item.get("enum"):
            field["enum"] = item["enum"]
        fields.append(field)
        target = item.get("items") if item.get("type") == "array" else item
        fields.extend(_fields(target if isinstance(target, dict) else {}, path, depth + 1))
    return fields


@router.get("/{step}")
def action_detail(
    step: str,
    request: Request,
    view: Literal["full", "compact"] = "full",
    context: TokenContext = Depends(get_token_context),
) -> dict[str, Any]:
    action = next((item for item in ACTIONS if item["step"] == step), None)
    if action is None:
        raise ApiError(404, "action_not_found", "动作不存在")
    if action["scope"] != SCOPE_ANY and action["scope"] not in context.scopes:
        raise ApiError(403, "insufficient_scope", "项目 Token 缺少该动作权限")

    spec = request.app.openapi()
    operation = spec.get("paths", {}).get(action["path"], {}).get(action["method"].lower())
    if operation is None:
        raise ApiError(404, "action_not_documented", "动作缺少 OpenAPI 定义")

    resolved = _resolve(operation, spec.get("components", {}))
    summary = {
        "step": action["step"],
        "method": action["method"],
        "path": action["path"],
        "scope": action["scope"],
        "description": action["description"],
        "query": action.get("query"),
        "requestExample": _request_example(resolved),
    }
    if view == "compact":
        media = (((resolved.get("requestBody") or {}).get("content") or {})
                 .get("application/json") or {})
        return {**summary, "fields": _fields(media.get("schema") or {})}
    return {**summary, "operation": resolved}
