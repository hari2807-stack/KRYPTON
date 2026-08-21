#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."

if [[ ! -f package-lock.json ]]; then
  npm install --package-lock-only
fi

npm ci
