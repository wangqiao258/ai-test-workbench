import json
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.deps import get_membership
from app.core.errors import ApiError
from app.db.models.identity import ProjectMember
from app.db.models.run import Exchange
from app.db.session import get_db
from app.schemas.query import (
    ExchangeDetailOut,
    RunCaseDetailOut,
    RunCaseOut,
    RunListOut,
)
from app.services.runs import (
    exchange_detail,
    load_exchange,
    resolve_run,
    resolve_run_case,
    run_case_detail,
    runs_page,
)
from app.services.runs import (
    list_run_cases as list_run_cases_service,
)

router = APIRouter(prefix="/projects/{project_id}/runs", tags=["query"])


@router.get("", response_model=RunListOut)
def list_runs(
    project_id: UUID,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    _: ProjectMember = Depends(get_membership),
    db: Session = Depends(get_db),
) -> RunListOut:
    return runs_page(db, project_id, page, page_size)


@router.get("/{run_ref}/cases", response_model=list[RunCaseOut])
def list_run_cases(
    project_id: UUID,
    run_ref: str,
    _: ProjectMember = Depends(get_membership),
    db: Session = Depends(get_db),
) -> list[RunCaseOut]:
    return list_run_cases_service(db, resolve_run(db, project_id, run_ref))


@router.get(
    "/{run_ref}/cases/{nodeid:path}/exchanges/{index}", response_model=ExchangeDetailOut
)
def get_exchange(
    project_id: UUID,
    run_ref: str,
    nodeid: str,
    index: int,
    _: ProjectMember = Depends(get_membership),
    db: Session = Depends(get_db),
) -> ExchangeDetailOut:
    run = resolve_run(db, project_id, run_ref)
    run_case = resolve_run_case(db, run, nodeid)
    return exchange_detail(db, load_exchange(db, run_case, index))


@router.get("/{run_ref}/cases/{nodeid:path}/har", response_model=None)
def get_case_har(
    project_id: UUID,
    run_ref: str,
    nodeid: str,
    _: ProjectMember = Depends(get_membership),
    db: Session = Depends(get_db),
) -> Response:
    run = resolve_run(db, project_id, run_ref)
    run_case = resolve_run_case(db, run, nodeid)
    exchanges = db.scalars(
        select(Exchange)
        .where(Exchange.run_case_id == run_case.id)
        .order_by(Exchange.exchange_index)
    ).all()
    if not exchanges:
        raise ApiError(404, "har_not_found", "该用例没有可导出的交换记录")
    entries = [
        {
            "startedDateTime": run.started_at.isoformat(),
            "time": item.elapsed_ms,
            "request": {
                "method": item.method, "url": item.url, "httpVersion": "HTTP/1.1",
                "cookies": [], "headers": item.request_headers or [],
                "queryString": [], "headersSize": -1,
                "bodySize": len(item.request_body or ""),
                "postData": {"mimeType": "application/json", "text": item.request_body or ""},
            },
            "response": {
                "status": item.status_code or 0, "statusText": "",
                "httpVersion": "HTTP/1.1", "cookies": [],
                "headers": item.response_headers or [],
                "content": {
                    "size": len(item.response_body or ""),
                    "mimeType": "application/json", "text": item.response_body or "",
                },
                "redirectURL": "", "headersSize": -1,
                "bodySize": len(item.response_body or ""),
            },
            "cache": {},
            "timings": {"send": 0, "wait": item.elapsed_ms, "receive": 0},
        }
        for item in exchanges
    ]
    payload = {"log": {"version": "1.2", "entries": entries,
                       "creator": {"name": "AI Test Workbench", "version": "1.0"}}}
    return Response(
        content=json.dumps(payload, ensure_ascii=False),
        media_type="application/json",
        headers={"Content-Disposition": 'attachment; filename="evidence.har"'},
    )


@router.get("/{run_ref}/cases/{nodeid:path}", response_model=RunCaseDetailOut)
def get_run_case(
    project_id: UUID,
    run_ref: str,
    nodeid: str,
    _: ProjectMember = Depends(get_membership),
    db: Session = Depends(get_db),
) -> RunCaseDetailOut:
    run = resolve_run(db, project_id, run_ref)
    return run_case_detail(db, resolve_run_case(db, run, nodeid))
