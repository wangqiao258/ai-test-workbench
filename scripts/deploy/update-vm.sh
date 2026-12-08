#!/bin/bash
# 在 VM 上更新到 origin/main：等待 Release Tag workflow 生成 tag，校验版本后重启服务。
# 用法：WAIT_SECONDS=180 /root/ai-test-workbench/scripts/deploy/update-vm.sh
set -euo pipefail

REPO="${REPO:-/root/ai-test-workbench}"
WAIT_SECONDS="${WAIT_SECONDS:-180}"

cd "$REPO"
git fetch origin main --tags
git reset --hard origin/main

deadline=$((SECONDS + WAIT_SECONDS))
until git describe --exact-match --tags HEAD >/dev/null 2>&1; do
  if [ "$SECONDS" -ge "$deadline" ]; then
    echo "[deploy] 失败：等待 HEAD tag 超时（${WAIT_SECONDS}s）" >&2
    exit 1
  fi
  sleep 5
  git fetch --tags --force origin >/dev/null 2>&1 || true
done

"$REPO/scripts/deploy/sync-version.sh"
"$REPO/scripts/deploy/check-version.sh"
systemctl restart ai-test-workbench-backend ai-test-workbench-frontend
echo "[deploy] 完成：$(git describe --exact-match --tags HEAD) $(git rev-parse --short HEAD)"
