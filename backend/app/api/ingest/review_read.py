"""供外部 AI 读取运行证据的只读接口。

项目由 X-Project-Token 绑定，因此 run/nodeid 即可定位，不需要再传项目 UUID。
所有接口仅使用 GET，要求 runs:read。
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.deps import SCOPE_RUNS_READ, ReadContext, require_read_context
from app.core.errors import ApiError
from app.db.models.run import Run
from app.db.session import get_db
from app.schemas.query import ExchangeDetailOut, RunCaseDetailOut
from app.services.runs import (
    exchange_detail,
    load_exchange,
    resolve_run,
    resolve_run_case,
    run_case_detail,
)

router = APIRouter(tags=["ingest"])

BodyLimit = Annotated[int, Query(
    ge=0, le=200000, description="请求/响应 body 的最大字符数；0 表示不截断")]


def _ensure_case_ticket(context: ReadContext, run: Run, nodeid: str) -> None:
    if context.ticket_resource is None:
        return
    if context.ticket_run != run.external_id or context.ticket_nodeid != nodeid:
        raise ApiError(403, "ticket_scope_limited", "票据只能读取该发现关联的用例")


@router.get(
    "/runs/{run_ref}/cases/{nodeid:path}/exchanges/{index}",
    response_model=ExchangeDetailOut,
)
def get_exchange(
    run_ref: str,
    nodeid: str,
    index: int,
    body_limit: BodyLimit = 4000,
    context: ReadContext = Depends(require_read_context(SCOPE_RUNS_READ)),
    db: Session = Depends(get_db),
) -> ExchangeDetailOut:
    run = resolve_run(db, context.project.id, run_ref)
    _ensure_case_ticket(context, run, nodeid)
    run_case = resolve_run_case(db, run, nodeid)
    exchange = load_exchange(db, run_case, index)
    return exchange_detail(db, exchange, body_limit)


@router.get("/runs/{run_ref}/cases/{nodeid:path}", response_model=RunCaseDetailOut)
def get_run_case(
    run_ref: str,
    nodeid: str,
    body_limit: BodyLimit = 4000,
    context: ReadContext = Depends(require_read_context(SCOPE_RUNS_READ)),
    db: Session = Depends(get_db),
) -> RunCaseDetailOut:
    run = resolve_run(db, context.project.id, run_ref)
    _ensure_case_ticket(context, run, nodeid)
    run_case = resolve_run_case(db, run, nodeid)
    return run_case_detail(db, run_case, body_limit)
