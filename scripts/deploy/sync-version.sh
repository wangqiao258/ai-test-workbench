#!/bin/bash
# 把 version.env 同步成当前最近的 git tag；供 systemd ExecStartPre 或部署脚本调用。
# tag 不会随分支 fetch 自动更新，必须显式拉取，否则 VM 会一直显示旧版本。
set -euo pipefail

REPO="${REPO:-/root/ai-test-workbench}"
ENV_FILE="$REPO/version.env"

cd "$REPO"
if ! git fetch --tags --force origin >/dev/null 2>&1; then
  echo "[sync-version] 警告：拉取远端 tag 失败，使用本地 tag" >&2
fi

ver="$(git describe --tags --abbrev=0 2>/dev/null | sed 's/^v//' || true)"
if [ -z "$ver" ]; then
  ver="$(git describe --tags --always --dirty 2>/dev/null || echo dev)"
fi

current="$(sed -n 's/^APP_VERSION=//p' "$ENV_FILE" 2>/dev/null || true)"
if [ "$current" = "$ver" ]; then
  exit 0
fi

printf 'APP_VERSION=%s\n' "$ver" > "$ENV_FILE"
echo "[sync-version] ${current:-<empty>} -> $ver"
