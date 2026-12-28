#!/usr/bin/env bash
# One-command local verification for PR-SENTINEL (POSIX shell / Git Bash).
set -euo pipefail

cd "$(dirname "$0")/.."

PYTHON="${PYTHON:-.venv/Scripts/python.exe}"
if [ ! -x "$PYTHON" ]; then
  PYTHON=".venv/bin/python"
fi
if [ ! -x "$PYTHON" ]; then
  PYTHON="python"
fi
RUFF="${RUFF:-.venv/Scripts/ruff.exe}"
if [ ! -x "$RUFF" ]; then
  RUFF=".venv/bin/ruff"
fi
if [ ! -x "$RUFF" ]; then
  RUFF="ruff"
fi

echo "== Lint =="
"$RUFF" check src tests benchmarks

echo "== Type check =="
"$PYTHON" -m mypy

echo "== Tests + coverage =="
"$PYTHON" -m coverage run -m pytest -q
"$PYTHON" -m coverage report

echo "== Web build =="
if [ -d web/node_modules ]; then
  (cd web && npm run build)
else
  echo "web/node_modules missing; run 'npm ci' in web/ first."
  exit 1
fi
