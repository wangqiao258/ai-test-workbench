#!/bin/bash
# 部署版本硬校验：HEAD 必须正好有一个 tag，且 version.env 与 tag 一致。
# 用于部署脚本或人工检查；不放进 systemd，避免 tag workflow 延迟时服务起不来。
set -euo pipefail

REPO="${REPO:-/root/ai-test-workbench}"
ENV_FILE="$REPO/version.env"

cd "$REPO"
tag="$(git describe --exact-match --tags HEAD 2>/dev/null || true)"
if [ -z "$tag" ]; then
  echo "[check-version] 失败：HEAD $(git rev-parse --short HEAD) 没有 tag" >&2
  exit 1
fi

expected="${tag#v}"
current="$(sed -n 's/^APP_VERSION=//p' "$ENV_FILE" 2>/dev/null || true)"
if [ "$current" != "$expected" ]; then
  echo "[check-version] 失败：version.env=$current，HEAD tag=$expected" >&2
  exit 1
fi

echo "[check-version] OK $expected ($tag)"
