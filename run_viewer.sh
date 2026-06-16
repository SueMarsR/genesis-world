#!/usr/bin/env bash
# Genesis 实时 3D viewer 启动器 (genesis-viewer:h20 镜像)。
#
# 本机无显示器 ($DISPLAY 空)，所以 viewer 在容器内画到一个虚拟屏 (Xvfb)，
# 经 x11vnc + noVNC 推成网页，你在本地浏览器里实时看 + 交互。
#
# 用法:
#   GPU=3 ./run_viewer.sh python examples/viewer_plugin/mouse_interaction.py
#   ./run_viewer.sh                      # 进容器交互 shell (显示链已起好)
#
# 然后本地浏览器打开:
#   http://<服务器IP>:6080/vnc.html      # 同内网直连 (本机 LAN IP 10.0.0.132)
# 若内网不通，先 SSH 端口转发再开 http://localhost:6080/vnc.html :
#   ssh -L 6080:localhost:6080 <你@服务器>
#
# 注意:
#   - 脚本里 scene 要 show_viewer=True 才会出窗口。
#   - Xvfb 下是软件 GL (llvmpipe, CPU 渲染)，简单场景流畅、复杂场景会慢。
#     物理仍在 GPU 上跑，只有 viewer 光栅化用 CPU。
#   - 不加 < /dev/null (那是 LuisaRender 专用)；viewer 保留交互 stdin。
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
IMAGE="genesis-viewer:h20"
NOVNC_PORT="${NOVNC_PORT:-6080}"

if ! docker image inspect "$IMAGE" >/dev/null 2>&1; then
    echo "错误: 镜像 $IMAGE 不存在。先构建:" >&2
    echo "  docker build -f docker-genesis/Dockerfile.viewer -t $IMAGE ./docker-genesis" >&2
    exit 1
fi

# 选 GPU: GPU=N 覆盖, 否则挑显存占用最低的一张。
if [[ -n "${GPU:-}" ]]; then
    DEV="$GPU"
else
    DEV="$(nvidia-smi --query-gpu=index,memory.used --format=csv,noheader,nounits \
        | sort -t',' -k2 -n | head -1 | cut -d',' -f1 | tr -d ' ')"
    [[ -z "$DEV" ]] && DEV=0
fi

echo "[run_viewer] 使用 GPU $DEV, 镜像 $IMAGE, noVNC 端口 $NOVNC_PORT" >&2
echo "[run_viewer] 浏览器打开: http://<服务器IP>:${NOVNC_PORT}/vnc.html" >&2

# 容器无外网。挂宿主 HuggingFace cache (只读) + 强制离线，这样 IPC 示例的
# snapshot_download 直接命中本地 cache 不走网 (与 run_docker.sh 一致)。HF_HOME 指向
# 独立挂载点而非 ~/.cache —— 直接挂 ~/.cache 会 shadow 掉 pip 可写的 ~/.local。
# 这让 run_viewer.sh 也能跑 IPC 等需要 HF 资产的 viewer 脚本 (genesis-viewer:h20
# 已含 quadrants 1.0.2 + uipc，是 genesis-ipc:h20 的超集)。
HF_ARGS=()
if [[ -d "$HOME/.cache/huggingface" ]]; then
    HF_ARGS=(-e HF_HUB_OFFLINE=1 -e HF_HOME=/hf-cache
             -v "$HOME/.cache/huggingface":/hf-cache:ro)
fi

# 注意区别于 run_docker.sh:
#   - --entrypoint /viewer_entry.sh : 先起显示链再 chain 进原 entrypoint
#   - -p NOVNC_PORT:6080            : 把容器内 noVNC 暴露出来
#   - DISPLAY=:99                   : viewer 走 Xvfb 虚拟屏
#   - PYOPENGL_PLATFORM=glx         : 强制走 GLX 开“在屏”X 窗口 (x11vnc 才抓得到)。
#       Genesis viewer 默认会按 native/egl/glx/osmesa 顺序试，egl 会建一个离屏 context
#       “成功”但 VNC 里看不到画面，所以这里显式钉死 glx。
#   - 无参数给 -t 交互；有参数也保留 -t 让 viewer 进程有正常终端语义 (不接 /dev/null)
DOCKER_ARGS=(
    --rm -it --gpus all
    --entrypoint /viewer_entry.sh
    -p "${NOVNC_PORT}:6080"
    -e NVIDIA_DRIVER_CAPABILITIES=all
    -e CUDA_VISIBLE_DEVICES="$DEV"
    -e GENESIS_FORCE_MONOLITH_SOLVER=1
    -e DISPLAY=:99
    -e PYOPENGL_PLATFORM=glx
    -e MPLCONFIGDIR=/tmp/mpl
    -e NUMBA_CACHE_DIR=/tmp/genesis-numba
    -e LOCAL_USER_ID="$(id -u)" -e LOCAL_GROUP_ID="$(id -g)"
    "${HF_ARGS[@]}"
    -v "$REPO":/workspace/Uni-Genesis
    -w /workspace/Uni-Genesis --shm-size=16gb
)

if [[ $# -eq 0 ]]; then
    exec docker run "${DOCKER_ARGS[@]}" "$IMAGE" bash
else
    exec docker run "${DOCKER_ARGS[@]}" "$IMAGE" "$@"
fi
