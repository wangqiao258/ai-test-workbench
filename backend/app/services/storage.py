import hashlib
import re
import shutil
import time
import uuid
from functools import lru_cache
from pathlib import Path

from app.core.config import get_settings

_SAFE_FILENAME = re.compile(r"[^A-Za-z0-9._-]+")


class LocalStorage:
    def __init__(self, root: Path):
        self.root = root

    def save(
        self,
        project_id: uuid.UUID,
        run_id: uuid.UUID,
        filename: str,
        data: bytes,
        content_type: str = "",
    ) -> tuple[str, int, str]:
        safe_name = _SAFE_FILENAME.sub("_", Path(filename).name)[:48] or "artifact"
        key = f"{project_id}/{run_id}/{uuid.uuid4().hex[:12]}-{safe_name}"
        path = self.root / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return key, len(data), hashlib.sha256(data).hexdigest()

    def read(self, key: str) -> bytes:
        root = self.root.resolve()
        path = (root / key).resolve()
        if root not in path.parents:
            raise ValueError("非法的存储路径")
        return path.read_bytes()

    def move_project_to_trash(self, project_id: uuid.UUID) -> None:
        sources = [
            ("artifacts", self.root / str(project_id)),
            ("specs", self.root / "specs" / str(project_id)),
        ]
        target = self.root / "_trash" / f"{project_id}-{int(time.time())}"
        target.mkdir(parents=True, exist_ok=True)
        for name, path in sources:
            try:
                shutil.move(str(path), str(target / name))
            except OSError:
                pass
        (target / "delete_after").write_text(str(time.time() + 10 * 24 * 60 * 60), encoding="utf-8")

    def purge_expired_trash(self, now: float | None = None) -> int:
        trash = self.root / "_trash"
        if not trash.is_dir():
            return 0
        now = time.time() if now is None else now
        removed = 0
        for entry in trash.iterdir():
            try:
                due = float((entry / "delete_after").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if due <= now:
                shutil.rmtree(entry, ignore_errors=True)
                removed += 1
        return removed


@lru_cache
def get_storage() -> LocalStorage:
    return LocalStorage(Path(get_settings().storage_dir))
