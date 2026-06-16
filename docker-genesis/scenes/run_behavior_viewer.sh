#!/bin/bash
# 在 noVNC 里实时查看一个 BEHAVIOR-1K 场景 (默认 Rs_int)。
#
# 端口与 industryEQA/USD 查看器 (6080) 区分开: 本脚本用 6090 (VNC 5910, DISPLAY :98),
# 以便两个查看器可同时运行。容器入口 /viewer_entry.sh 已支持用
# NOVNC_PORT / VNC_PORT / DISPLAY_NUM 覆盖端口。
#
#   显示链: Genesis(GLX) -> Xvfb :98 -> x11vnc :5910 -> websockify/noVNC :6090
#   浏览器: http://<server-ip>:6090/vnc.html   (SSH -L 6090:localhost:6090 转发后)
#
# 用法:
#   docker-genesis/scenes/run_behavior_viewer.sh [场景名] [附加参数...]
#   docker-genesis/scenes/run_behavior_viewer.sh Rs_int
#   docker-genesis/scenes/run_behavior_viewer.sh restaurant_diner --no-ceiling
#
# 前置: 该场景引用的物体需先解密成明文 USD:
#   python /nvme2/matianyi/uni-genesis/decrypt_behavior_usd.py --scene <场景名>
set -euo pipefail

SCENE="${1:-Rs_int}"
shift || true
EXTRA=("$@")

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
BEHAVIOR_HOST="/nvme2/matianyi/uni-genesis/behavior-1k"
NOVNC_PORT="${NOVNC_PORT:-6090}"
VNC_PORT="${VNC_PORT:-5910}"
DISPLAY_NUM="${DISPLAY_NUM:-98}"
NAME="${NAME:-genesis-behavior-viewer}"

# 选当前显存占用最低的 GPU。
DEV=$(nvidia-smi --query-gpu=index,memory.used --format=csv,noheader,nounits \
        | sort -t, -k2 -n | head -1 | cut -d, -f1 | tr -d ' ')
echo "[run] scene=$SCENE  GPU=$DEV  noVNC=:$NOVNC_PORT  extra=${EXTRA[*]:-(none)}"
echo "[run] 浏览器打开: http://<server-ip>:$NOVNC_PORT/vnc.html"

exec docker run -d --rm --name "$NAME" --gpus all \
  --entrypoint /viewer_entry.sh -p "${NOVNC_PORT}:${NOVNC_PORT}" \
  -e NOVNC_PORT="$NOVNC_PORT" -e VNC_PORT="$VNC_PORT" -e DISPLAY_NUM="$DISPLAY_NUM" \
  -e NVIDIA_DRIVER_CAPABILITIES=all -e CUDA_VISIBLE_DEVICES="$DEV" \
  -e GENESIS_FORCE_MONOLITH_SOLVER=1 -e DISPLAY=":$DISPLAY_NUM" -e PYOPENGL_PLATFORM=glx \
  -e BEHAVIOR_ROOT=/behavior-1k/behavior-1k-assets \
  -e LOCAL_USER_ID="$(id -u)" -e LOCAL_GROUP_ID="$(id -g)" \
  -v "$REPO_ROOT":/workspace/Uni-Genesis \
  -v "$BEHAVIOR_HOST":/behavior-1k:ro \
  -w /workspace/Uni-Genesis --shm-size=16gb genesis-usd:h20 \
  python docker-genesis/scenes/view_behavior_scene.py \
    --assemble "$SCENE" --backend gpu --all-fixed "${EXTRA[@]}"
