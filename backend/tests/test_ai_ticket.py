from urllib.parse import parse_qs, urlparse
from uuid import uuid4

import jwt
import pytest

from app.core.deps import _ticket_error
from app.core.security import create_ai_ticket, decode_ai_ticket
from app.services.review import _ai_ticket


def _resource(kind: str, resource_id: str) -> str:
    result = _ai_ticket(
        uuid4(),
        kind=kind,
        resource_id=resource_id,
        run_ref="RUN-1",
        nodeid="tests/test_order.py::test_create_order",
    )
    ticket = parse_qs(urlparse(result.url).query)["ticket"][0]
    return decode_ai_ticket(ticket)["res"]


def _mint(ttl_minutes: int = 60) -> str:
    ticket, _ = create_ai_ticket(
        project_id=uuid4(),
        resource="finding:FND-1",
        run_ref="RUN-1",
        nodeid="tests/test_order.py::test_create_order",
        ttl_minutes=ttl_minutes,
    )
    return ticket


def _mutate(ticket: str) -> str:
    header, payload, signature = ticket.split(".")
    index = len(payload) // 2
    flipped = "A" if payload[index] != "A" else "B"
    return f"{header}.{payload[:index]}{flipped}{payload[index + 1:]}.{signature}"


def test_finding_ticket_uses_singular_resource() -> None:
    assert _resource("findings", "FND-1") == "finding:FND-1"


def test_defect_ticket_uses_singular_resource() -> None:
    assert _resource("defects", "DEF-1001") == "defect:DEF-1001"


def test_ticket_errors_are_distinguishable() -> None:
    """票据被改写、过期、截断要给出不同错误码，前端才能提示正确动作。"""
    tampered = _mutate(_mint())
    with pytest.raises(jwt.InvalidSignatureError):
        decode_ai_ticket(tampered)
    assert _ticket_error(jwt.InvalidSignatureError("x"), tampered).code == "ticket_bad_signature"

    expired = _mint(ttl_minutes=-1)
    with pytest.raises(jwt.ExpiredSignatureError):
        decode_ai_ticket(expired)
    error = _ticket_error(jwt.ExpiredSignatureError("x"), expired)
    assert error.code == "ticket_expired"
    assert error.details is not None and error.details["expiresAt"]

    truncated = _mint()[:40]
    with pytest.raises(jwt.DecodeError):
        decode_ai_ticket(truncated)
    assert _ticket_error(jwt.DecodeError("x"), truncated).code == "ticket_malformed"
