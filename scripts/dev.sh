#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
if [[ -x .venv/bin/python ]]; then
  python_path=.venv/bin/python
else
  python_path=python3
fi
if [[ "${TELEMETRY_SKIP_BUILD:-0}" != 1 ]]; then
  if [[ ! -d frontend/node_modules ]]; then npm --prefix frontend install; fi
  if [[ -x frontend/node_modules/.bin/vite ]]; then
    npm --prefix frontend run build:vite
  else
    npm --prefix frontend run build
  fi
fi
if [[ "${TELEMETRY_OFFLINE:-0}" != 1 ]] && "$python_path" -c 'import fastapi, uvicorn' 2>/dev/null; then
  exec "$python_path" -m uvicorn backend.app.main:app --host 127.0.0.1 --port "${TELEMETRY_HTTP_PORT:-8000}"
fi
exec "$python_path" -m backend.app.offline
