#!/usr/bin/env bash
# Launcher for the headless Jenga physics WebSocket server.
#
# Unlike run_viewer.sh, this needs NO display chain — no Xvfb, no x11vnc,
# no noVNC, no GPU. It runs Genesis on the CPU backend (the ~6-box Jenga
# scene is tiny) and only opens a WebSocket. The browser page
# Science-Vision/viewer/jenga_sandbox.html does all the rendering and
# connects to this port for real physics.
#
# Usage:
#   ./run_jenga_ws.sh                 # foreground, port 6086
#   WS_PORT=6087 ./run_jenga_ws.sh
#
# Then open in a browser (same LAN as the viewer host):
#   http://10.0.0.132:8080/viewer/jenga_sandbox.html
#   (the page defaults to connecting ws://<page-host>:6086; override with
#    ?ws=10.0.0.132:6086 if the physics server runs on a different host)
#
# Stop with Ctrl-C (or: docker rm -f jenga-ws).
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
IMAGE="genesis-viewer:h20"
WS_PORT="${WS_PORT:-6086}"
NAME="${NAME:-jenga-ws}"

if ! docker image inspect "$IMAGE" >/dev/null 2>&1; then
    echo "error: image $IMAGE not found." >&2
    exit 1
fi

# Remove any stale container with the same name.
docker rm -f "$NAME" >/dev/null 2>&1 || true

echo "[jenga-ws] starting headless CPU physics server on port ${WS_PORT}"
echo "[jenga-ws] browser page: http://10.0.0.132:8080/viewer/jenga_sandbox.html"

# CPU backend → no --gpus. Mount the repo so genesis (+quadrants in the
# image) imports; install websockets on the fly (absent from the image).
#
# Genesis always builds an offscreen rasterizer at scene.build() even with
# show_viewer=False (it is "always needed for depth/seg masks"), which needs
# a GL context. We give it a throwaway Xvfb display so that context inits
# (falls back to software pyglet) — we NEVER actually render frames here
# (no cameras; the browser does all rendering), so software GL is free.
exec docker run --rm -i \
    --name "$NAME" \
    -p "${WS_PORT}:${WS_PORT}" \
    -w /workspace/Uni-Genesis \
    -e PYTHONPATH=/workspace/Uni-Genesis \
    -e GENESIS_FORCE_MONOLITH_SOLVER=1 \
    -e PYOPENGL_PLATFORM=glx \
    -v "$REPO":/workspace/Uni-Genesis \
    --entrypoint bash \
    "$IMAGE" -lc "
        python -c 'import websockets' 2>/dev/null || pip install -q websockets
        Xvfb :99 -screen 0 640x480x24 >/tmp/xvfb.log 2>&1 &
        sleep 2
        export DISPLAY=:99
        exec python docker-genesis/jenga_ws_server.py --host 0.0.0.0 --port ${WS_PORT}
    "
