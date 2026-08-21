#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [ ! -d "$ROOT/.venv" ]; then
  echo "Virtualenv missing. Run scripts/install.sh first."
  exit 1
fi

# shellcheck disable=SC1091
source "$ROOT/.venv/bin/activate"

HOST="${KRYPTON_HOST:-127.0.0.1}"
PORT="${KRYPTON_PORT:-8000}"

exec uvicorn backend.main:app --host "$HOST" --port "$PORT"
