"""版本号来源：APP_VERSION 环境变量 → 当前提交的 tag → 短提交 SHA → 安装元数据。"""

import os
import subprocess
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as installed_version
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]


def _installed_version() -> str | None:
    try:
        return installed_version("ai-test-workbench-backend").split("+", 1)[0]
    except PackageNotFoundError:
        return None


def _git_output(*args: str) -> str | None:
    try:
        result = subprocess.run(
            ["git", *args],
            cwd=_ROOT,
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    raw = result.stdout.strip()
    if result.returncode != 0 or not raw:
        return None
    return raw.removeprefix("v")


def _git_version() -> str | None:
    return _git_output("describe", "--tags", "--exact-match") or _git_output(
        "rev-parse", "--short", "HEAD"
    )


def _resolve_version() -> str:
    return (
        os.environ.get("APP_VERSION", "").strip()
        or _git_version()
        or _installed_version()
        or "unknown"
    )


__version__ = _resolve_version()
