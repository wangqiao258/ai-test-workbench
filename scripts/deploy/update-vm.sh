#!/bin/bash
# 在 VM 上更新到 origin/main：等待 Release Tag workflow 生成 tag，校验版本，
# 重新构建前端静态产物并重启后端服务。
# 前端由 nginx 直接托管 frontend/dist，没有独立服务，所以源码更新后必须重新构建。
# 用法：sudo WAIT_SECONDS=180 /opt/ai-test-workbench/scripts/deploy/update-vm.sh
set -euo pipefail

REPO="${REPO:-/opt/ai-test-workbench}"
WAIT_SECONDS="${WAIT_SECONDS:-180}"
BACKEND="${BACKEND:-ai-test-workbench.service}"
RUNNER="${RUNNER:-ai-test-workbench-runner.service}"

[ "$(id -u)" -eq 0 ] || { echo "[deploy] 失败：需要 root 或 sudo 运行" >&2; exit 1; }

# 仓库属主是 workbench：git 与前端构建都以它身份执行，
# 否则 git 会因 dubious ownership 拒绝，产物属主也会错乱。
OWNER="$(stat -c '%U' "$REPO")"
as_owner() { sudo -u "$OWNER" -- "$@"; }

as_owner git -C "$REPO" fetch origin main --tags
as_owner git -C "$REPO" reset --hard origin/main

deadline=$((SECONDS + WAIT_SECONDS))
until as_owner git -C "$REPO" describe --exact-match --tags HEAD >/dev/null 2>&1; do
  if [ "$SECONDS" -ge "$deadline" ]; then
    echo "[deploy] 失败：等待 HEAD tag 超时（${WAIT_SECONDS}s）" >&2
    exit 1
  fi
  sleep 5
  as_owner git -C "$REPO" fetch --tags --force origin >/dev/null 2>&1 || true
done

as_owner env REPO="$REPO" "$REPO/scripts/deploy/sync-version.sh"
as_owner env REPO="$REPO" "$REPO/scripts/deploy/check-version.sh"

# 构建到 dist.new 再原子切换：构建失败时线上仍是旧产物，不会出现半成品。
[ -d "$REPO/frontend/node_modules" ] || as_owner npm --prefix "$REPO/frontend" ci
as_owner npm --prefix "$REPO/frontend" run build -- --outDir dist.new
rm -rf "$REPO/frontend/dist.prev"
mv "$REPO/frontend/dist" "$REPO/frontend/dist.prev"
mv "$REPO/frontend/dist.new" "$REPO/frontend/dist"

systemctl restart "$BACKEND"
# runner 是可选组件（默认 disabled）：只在已启用时跟着重启，避免误启动。
if systemctl is-enabled --quiet "$RUNNER"; then
  systemctl restart "$RUNNER"
fi

echo "[deploy] 完成：$(as_owner git -C "$REPO" describe --exact-match --tags HEAD) $(as_owner git -C "$REPO" rev-parse --short HEAD)"
