from urllib.parse import parse_qs, urlparse
from uuid import uuid4

from app.core.security import decode_ai_ticket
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


def test_finding_ticket_uses_singular_resource() -> None:
    assert _resource("findings", "FND-1") == "finding:FND-1"


def test_defect_ticket_uses_singular_resource() -> None:
    assert _resource("defects", "DEF-1001") == "defect:DEF-1001"
