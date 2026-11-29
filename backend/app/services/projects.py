import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import ApiError
from app.core.secrets import decrypt_secret
from app.core.time import utcnow
from app.db.models.identity import ProjectMember
from app.db.models.project import Project, ProjectSecret
from app.db.models.review import AuditLog
from app.schemas.project import ProjectCreateIn, ProjectOut, ProjectUpdateIn
from app.schemas.secret import SecretOut


def record_audit(
    db: Session,
    project_id: uuid.UUID,
    actor_user_id: uuid.UUID | None,
    entity_type: str,
    entity_id: str,
    action: str,
    *,
    before: dict | None = None,
    after: dict | None = None,
) -> None:
    db.add(
        AuditLog(
            project_id=project_id,
            entity_type=entity_type,
            entity_id=entity_id,
            action=action,
            actor_user_id=actor_user_id,
            before=before,
            after=after,
        )
    )


def get_project_or_404(db: Session, project_id: uuid.UUID) -> Project:
    project = db.get(Project, project_id)
    if project is None:
        raise ApiError(404, "project_not_found", "项目不存在")
    return project


def project_out(project: Project, role: str) -> ProjectOut:
    return ProjectOut(
        id=project.id,
        name=project.name,
        entries=project.entries or [],
        test_repo_url=project.test_repo_url,
        test_repo_ref=project.test_repo_ref,
        updated_at=project.updated_at,
        role=role,
    )


def list_project_outs(db: Session, user_id: uuid.UUID) -> list[ProjectOut]:
    rows = db.execute(
        select(Project, ProjectMember.role)
        .join(ProjectMember, ProjectMember.project_id == Project.id)
        .where(ProjectMember.user_id == user_id)
        .order_by(Project.name)
    ).all()
    return [project_out(project, role) for project, role in rows]


def create_project(db: Session, user_id: uuid.UUID, payload: ProjectCreateIn) -> Project:
    is_admin = db.scalar(
        select(ProjectMember)
        .where(ProjectMember.user_id == user_id, ProjectMember.role == "admin")
        .limit(1)
    )
    if is_admin is None:
        raise ApiError(403, "forbidden", "仅项目管理员可以创建项目")

    project = Project(
        name=payload.name,
        entries=[entry.model_dump() for entry in payload.entries],
    )
    db.add(project)
    db.flush()
    db.add(ProjectMember(project_id=project.id, user_id=user_id, role="admin"))
    record_audit(
        db,
        project.id,
        user_id,
        "project",
        str(project.id),
        "create",
        after={"name": project.name, "entries": project.entries},
    )
    return project


def update_project(
    db: Session, project: Project, payload: ProjectUpdateIn, actor_user_id: uuid.UUID
) -> Project:
    updates = payload.model_dump(exclude_unset=True, exclude_none=True)
    before = {key: getattr(project, key) for key in updates}
    for key, value in updates.items():
        setattr(project, key, value)
    record_audit(
        db,
        project.id,
        actor_user_id,
        "project",
        str(project.id),
        "update",
        before=before,
        after=updates,
    )
    return project


def delete_project(db: Session, project: Project, actor_user_id: uuid.UUID) -> None:
    membership_count = (
        db.scalar(
            select(func.count(ProjectMember.project_id)).where(
                ProjectMember.user_id == actor_user_id
            )
        )
        or 0
    )
    if membership_count <= 1:
        raise ApiError(
            409,
            "last_project",
            "这是你唯一参与的项目，删除后将无法进入工作台；请先创建或加入其他项目",
        )
    db.delete(project)


def list_project_secret_outs(
    db: Session, project_id: uuid.UUID, *, include_value: bool = False
) -> list[SecretOut]:
    items = list(
        db.scalars(
            select(ProjectSecret)
            .where(ProjectSecret.project_id == project_id)
            .order_by(ProjectSecret.key)
        )
    )
    now = utcnow()
    return [
        SecretOut(
            key=item.key,
            description=item.description,
            expires_at=item.expires_at,
            last_used_at=item.last_used_at,
            updated_at=item.updated_at,
            expired=item.expires_at is not None and item.expires_at <= now,
            value=decrypt_secret(item.value_ciphertext) if include_value else None,
        )
        for item in items
    ]
