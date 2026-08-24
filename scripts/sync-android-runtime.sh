#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ANDROID_DIR="$ROOT/android"
PY_DEST="$ANDROID_DIR/app/src/main/python/backend"
WWW_DEST="$ANDROID_DIR/app/src/main/assets/www"

rm -rf "$PY_DEST" "$WWW_DEST"
mkdir -p "$(dirname "$PY_DEST")" "$WWW_DEST"
cp -a "$ROOT/backend" "$PY_DEST"
cp -a "$ROOT/frontend/." "$WWW_DEST/"
find "$PY_DEST" -type d -name '__pycache__' -prune -exec rm -rf {} +
find "$PY_DEST" -type f -name '*.pyc' -delete
echo "Synced backend -> $PY_DEST"
echo "Synced frontend -> $WWW_DEST"
