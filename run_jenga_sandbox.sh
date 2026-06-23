#!/usr/bin/env bash
# One-command bring-up / recovery for the interactive Jenga sandbox.
#
# The sandbox has two halves that have BOTH been observed to disappear:
#   1. the frontend page, which lives in the Science-Vision viewer dir — a
#      directory that is NOT under our git and gets rewritten by their
#      deploy/checkout, deleting our untracked file (→ 404);
#   2. the backend physics container, launched with `--rm`, which vanishes
#      entirely once stopped (→ "cannot reach ws://…:6086").
#
# This script restores both. The SOURCE OF TRUTH for the page is here in
# Uni-Genesis (docker-genesis/sandbox_web/jenga_sandbox.html); we copy it
# into the viewer dir every run, so a deploy that wiped it is healed by
# simply re-running this.
#
# Usage:
#   ./run_jenga_sandbox.sh            # restore page + (re)launch backend (foreground)
#   ./run_jenga_sandbox.sh --page-only   # just restore the HTML, don't touch backend
#
# Then open (same LAN as the host):
#   http://10.0.0.132:8080/viewer/jenga_sandbox.html
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SRC="$REPO/docker-genesis/sandbox_web/jenga_sandbox.html"
VIEWER_DIR="${VIEWER_DIR:-/home/matianyi/Science-Vision/viewer}"
DEST="$VIEWER_DIR/jenga_sandbox.html"

# ── 1. restore the frontend page into the viewer dir ───────────────────────
if [[ ! -f "$SRC" ]]; then
    echo "error: source page missing: $SRC" >&2
    exit 1
fi
if [[ ! -d "$VIEWER_DIR" ]]; then
    echo "error: viewer dir not found: $VIEWER_DIR (set VIEWER_DIR=...)" >&2
    exit 1
fi
cp "$SRC" "$DEST"
echo "[sandbox] frontend installed -> $DEST"

if [[ "${1:-}" == "--page-only" ]]; then
    echo "[sandbox] page-only mode; leaving backend as-is."
    exit 0
fi

# ── 2. (re)launch the backend physics WS server ─────────────────────────────
echo "[sandbox] launching backend physics server (port 6086)…"
exec "$REPO/run_jenga_ws.sh"
