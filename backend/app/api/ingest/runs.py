from fastapi import APIRouter, Depends, Header
from sqlalchemy.orm import Session

from app.core.deps import SCOPE_RUNS_WRITE, TokenContext, get_token_context, require_token_scope
from app.db.models.project import Project
from app.db.session import get_db
from app.schemas.ingest import RunIngestIn, RunIngestOut
from app.services.idempotency import begin_idempotent, digest_model, finish_idempotent
from app.services.ingestion import ingest_run
from app.services.storage import get_storage

router = APIRouter(prefix="/runs", tags=["ingest"])


@router.post("", response_model=RunIngestOut)
def upload_run(
    payload: RunIngestIn,
    idempotency_key: str = Header(alias="Idempotency-Key"),
    project: Project = Depends(require_token_scope(SCOPE_RUNS_WRITE)),
    context: TokenContext = Depends(get_token_context),
    db: Session = Depends(get_db),
) -> RunIngestOut:
    if payload.validate_only:
        return ingest_run(db, project.id, payload, get_storage(), context.token_id)
    record, replay = begin_idempotent(
        db, project.id, "runs", idempotency_key, digest_model(payload)
    )
    if replay is not None:
        return replay

    result = ingest_run(db, project.id, payload, get_storage(), context.token_id)
    finish_idempotent(record, result.model_dump(mode="json"))
    db.commit()
    return result
