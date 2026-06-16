#!/bin/bash
# Viewer entrypoint: bring up a headless display + VNC + noVNC chain, then hand
# off to the original /entrypoint.sh (which editable-installs Genesis and drops
# to the host user via gosu) to run the user's command with show_viewer=True.
#
#   Genesis viewer (GLX) -> Xvfb :99 -> x11vnc :5900 -> websockify/noVNC :6080
#                                                     -> browser http://host:6080/vnc.html
#
# The display stack runs as root (started here, before gosu). DISPLAY=:99 is
# exported so it's inherited by the user process /entrypoint.sh exec's.
set -e

DISPLAY_NUM="${DISPLAY_NUM:-99}"
SCREEN_GEOM="${SCREEN_GEOM:-1280x800x24}"
VNC_PORT="${VNC_PORT:-5900}"
NOVNC_PORT="${NOVNC_PORT:-6080}"
export DISPLAY=":${DISPLAY_NUM}"

LOGDIR=/tmp/viewer-logs
mkdir -p "$LOGDIR"
chmod 0777 "$LOGDIR" 2>/dev/null || true

cleanup() {
    # Best-effort teardown of the background display chain on exit.
    for pid in "$WEBSOCKIFY_PID" "$X11VNC_PID" "$FLUXBOX_PID" "$XVFB_PID"; do
        [ -n "$pid" ] && kill "$pid" 2>/dev/null || true
    done
}
trap cleanup EXIT INT TERM

echo "[viewer] starting Xvfb on ${DISPLAY} (${SCREEN_GEOM}) ..."
Xvfb "${DISPLAY}" -screen 0 "${SCREEN_GEOM}" -ac +extension GLX +render -noreset \
    > "$LOGDIR/xvfb.log" 2>&1 &
XVFB_PID=$!

# Wait for the X server to accept connections (xdpyinfo polls until ready).
for i in $(seq 1 50); do
    if xdpyinfo -display "${DISPLAY}" >/dev/null 2>&1; then break; fi
    sleep 0.2
done
if ! xdpyinfo -display "${DISPLAY}" >/dev/null 2>&1; then
    echo "[viewer] ERROR: Xvfb failed to come up; see $LOGDIR/xvfb.log" >&2
    cat "$LOGDIR/xvfb.log" >&2 || true
    exit 1
fi
echo "[viewer] Xvfb up. GL renderer:"
glxinfo -display "${DISPLAY}" 2>/dev/null | grep -iE 'OpenGL renderer|OpenGL version' | sed 's/^/[viewer]   /' || true

echo "[viewer] starting fluxbox WM ..."
fluxbox > "$LOGDIR/fluxbox.log" 2>&1 &
FLUXBOX_PID=$!

echo "[viewer] starting x11vnc on :${VNC_PORT} ..."
x11vnc -display "${DISPLAY}" -forever -shared -nopw -rfbport "${VNC_PORT}" -quiet \
    > "$LOGDIR/x11vnc.log" 2>&1 &
X11VNC_PID=$!

echo "[viewer] starting noVNC/websockify on :${NOVNC_PORT} ..."
websockify --web=/usr/share/novnc "${NOVNC_PORT}" "localhost:${VNC_PORT}" \
    > "$LOGDIR/websockify.log" 2>&1 &
WEBSOCKIFY_PID=$!

echo "[viewer] ============================================================"
echo "[viewer]  Open in your browser:  http://<server-ip>:${NOVNC_PORT}/vnc.html"
echo "[viewer]  (no password set; click Connect)"
echo "[viewer] ============================================================"

# Hand off to the original entrypoint: it editable-installs Genesis and execs
# "$@" as the host user via gosu, inheriting DISPLAY=:99.
exec /entrypoint.sh "$@"
