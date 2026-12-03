#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
if [[ -x .venv/bin/python ]]; then
  python_path=.venv/bin/python
else
  python_path=python3
fi
npm --prefix frontend test
if [[ -x frontend/node_modules/.bin/tsc ]]; then
  npm --prefix frontend run typecheck
  npm --prefix frontend run lint
else
  (cd frontend && node node_modules/typescript/bin/tsc --noEmit && node node_modules/eslint/bin/eslint.js src)
fi
npm --prefix frontend run build
"$python_path" -m unittest discover -s backend/tests -v
"$python_path" -m unittest discover -s simulation/tests -v
"$python_path" -m unittest discover -s firmware/test -v
"$python_path" firmware/shared/generate.py --check
"$python_path" hardware/build_cad.py --check
if command -v "${CXX:-c++}" >/dev/null; then
  "$python_path" firmware/test/run.py
else
  printf 'Skipped C++ native test: compiler unavailable\n'
fi
