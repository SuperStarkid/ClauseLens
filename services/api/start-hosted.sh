#!/usr/bin/env bash
set -euo pipefail

if [[ "${CLAUSELENS_PUBLIC_ACCESS:-0}" != 1 ]]; then
  : "${CLAUSELENS_ACCESS_CODE:?Set the workspace password in the service environment}"
fi
export CLAUSELENS_DATA_DIR="${CLAUSELENS_DATA_DIR:-${RAILWAY_VOLUME_MOUNT_PATH:-/app/data/workspaces}}"

.venv/bin/python -m uvicorn services.api.documents:app --host 127.0.0.1 --port 8000 &
api=$!
node apps/web/node_modules/next/dist/bin/next start apps/web --hostname 0.0.0.0 --port "${PORT:-3000}" &
web=$!
trap 'kill "$api" "$web" 2>/dev/null || true' EXIT
trap 'exit 143' TERM
trap 'exit 130' INT
wait -n "$api" "$web"
