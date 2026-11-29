import os
from dataclasses import dataclass

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

import app.db.models  # noqa: F401 - 确保所有表注册到 metadata
from app.core.config import get_settings
from app.core.security import create_access_token, generate_api_token, hash_password
from app.db.base import Base
from app.db.models.identity import AppUser, ProjectMember
from app.db.models.project import ApiToken, Project
from app.db.session import SessionLocal
from app.main import app

TOKEN_SCOPES = [
    "assets:read",
    "assets:write",
    "catalog:write",
    "specs:write",
    "runs:write",
    "analysis:write",
    "secrets:read",
]


@dataclass(frozen=True)
class Seed:
    project_id: str
    token: str
    admin_jwt: str
    viewer_jwt: str
    reviewer_jwt: str


@pytest.fixture(scope="session", autouse=True)
def _require_integration_db() -> None:
    if os.environ.get("AITEST_RUN_INTEGRATION") != "1":
        pytest.skip("设置 AITEST_RUN_INTEGRATION=1 且配置 PostgreSQL 后运行集成测试")

    engine = create_engine(get_settings().database_url)
    try:
        with engine.connect() as connection:
            exists = connection.execute(text("select to_regclass('public.project')")).scalar()
    except Exception as exc:  # noqa: BLE001 - 连接失败需要给出明确原因
        pytest.fail(f"无法连接 PostgreSQL：{exc}")
    if exists is None:
        pytest.fail("集成测试库尚未迁移，请先执行 alembic upgrade head")


@pytest.fixture(autouse=True)
def _clean_db(_require_integration_db: None) -> None:
    names = ", ".join(f'"{table.name}"' for table in Base.metadata.sorted_tables)
    with SessionLocal() as db:
        db.execute(text(f"TRUNCATE TABLE {names} RESTART IDENTITY CASCADE"))
        db.commit()
    yield


@pytest.fixture(scope="session")
def client() -> TestClient:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def seed() -> Seed:
    with SessionLocal() as db:
        project = Project(name="集成测试项目", entries=[])
        db.add(project)
        db.flush()

        admin = AppUser(
            email="admin@integration.local",
            display_name="Admin",
            password_hash=hash_password("AdminPass123"),
        )
        viewer = AppUser(
            email="viewer@integration.local",
            display_name="Viewer",
            password_hash=hash_password("ViewerPass123"),
        )
        reviewer = AppUser(
            email="reviewer@integration.local",
            display_name="Reviewer",
            password_hash=hash_password("ReviewerPass123"),
        )
        db.add_all([admin, viewer, reviewer])
        db.flush()
        db.add_all(
            [
                ProjectMember(project_id=project.id, user_id=admin.id, role="admin"),
                ProjectMember(project_id=project.id, user_id=viewer.id, role="viewer"),
                ProjectMember(project_id=project.id, user_id=reviewer.id, role="reviewer"),
            ]
        )

        raw, prefix, digest = generate_api_token()
        db.add(
            ApiToken(
                project_id=project.id,
                name="integration",
                token_prefix=prefix,
                token_hash=digest,
                token_ciphertext="",
                scopes=TOKEN_SCOPES,
            )
        )
        db.commit()

        return Seed(
            project_id=str(project.id),
            token=raw,
            admin_jwt=create_access_token(admin.id),
            viewer_jwt=create_access_token(viewer.id),
            reviewer_jwt=create_access_token(reviewer.id),
        )
