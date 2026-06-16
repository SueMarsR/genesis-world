#!/usr/bin/env bash
# Genesis Docker 启动器 (genesis-dev:h20 镜像) — 渲染 / pyuipc / LuisaRender 用。
#
# 用法:
#   ./run_docker.sh                              # 进容器交互 shell
#   ./run_docker.sh python docker-genesis/luisa_test.py   # 跑脚本 (路径相对 repo 根)
#   GPU=3 ./run_docker.sh python ...             # 手动指定 GPU
#   GPU=3 ./run_docker.sh python examples/IPC_Solver/ipc_objects_falling.py
#                                                # IPC 示例: 自动选 genesis-ipc:h20 (含 quadrants 1.0.2)
#   IMAGE=xxx ./run_docker.sh python ...         # 手动覆盖镜像 (优先级最高)
#
# 自动处理:
#   - docker run -i + < /dev/null    (LuisaRender 的 NVRTC 编译器需要有效 stdin, 否则 abort)
#   - --gpus all + NVIDIA_DRIVER_CAPABILITIES=all  (Vulkan/EGL 能力; compose 的 deploy 不注入)
#   - 以宿主用户身份运行, 挂载文件保持 host-owned
#   - GENESIS_FORCE_MONOLITH_SOLVER / TORCH_CUDA_ARCH_LIST 已 bake 进镜像
#   - HF_HUB_OFFLINE + 挂载宿主 HuggingFace cache (只读)  (容器无外网; IPC 示例要 snapshot_download
#     的资产, 宿主 ~/.cache/huggingface 已有, 离线读即可)
#
# 镜像: 默认 genesis-dev:h20; 命令引用 examples/IPC_Solver/ 时自动切 genesis-ipc:h20
#   (IPC 求解器需 quadrants 1.0.2 的 qd.ndrange(axes=))。IMAGE= 可覆盖此自动选择。
#   构建 IPC 镜像: docker build -f docker-genesis/Dockerfile.ipc -t genesis-ipc:h20 .
#
# 注意: Nyx 渲染在本机崩溃 (eglcore segfault), 路径追踪请用 LuisaRender。
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# 镜像选择: IMAGE 显式覆盖优先。否则默认 genesis-dev:h20, 但若命令引用了
# examples/IPC_Solver/ 下的脚本则自动切到 genesis-ipc:h20 —— IPC 求解器调用
# qd.ndrange(..., axes=...), genesis-dev:h20 的 quadrants 0.8.0 不支持该参数
# (报 "ndrange() got an unexpected keyword argument 'axes'"), genesis-ipc:h20
# 叠加了 quadrants 1.0.2 才能编译。
if [[ -n "${IMAGE:-}" ]]; then
    IMAGE="$IMAGE"
elif [[ "$*" == *"examples/IPC_Solver/"* ]]; then
    IMAGE="genesis-ipc:h20"
    echo "[run_docker] 检测到 IPC_Solver 脚本, 自动使用镜像 $IMAGE (可用 IMAGE= 覆盖)" >&2
else
    IMAGE="genesis-dev:h20"
fi

# 容器无外网。宿主的 HuggingFace cache 挂进去 (只读) + 强制离线, 这样 snapshot_download
# (IPC 示例的资产) 直接命中本地 cache, 不走网。HF_HOME 指向独立挂载点而非 ~/.cache ——
# 直接挂 ~/.cache 会 shadow 掉 pip 可写的 ~/.local 导致 editable 安装权限失败 (实测)。
HF_ARGS=()
if [[ -d "$HOME/.cache/huggingface" ]]; then
    HF_ARGS=(-e HF_HUB_OFFLINE=1 -e HF_HOME=/hf-cache
             -v "$HOME/.cache/huggingface":/hf-cache:ro)
fi

if ! docker image inspect "$IMAGE" >/dev/null 2>&1; then
    echo "错误: 镜像 $IMAGE 不存在。先构建: cd docker-genesis && docker compose build" >&2
    exit 1
fi

# 选 GPU: GPU=N 覆盖, 否则挑显存占用最低的一张 (容器内仍按此 index)。
if [[ -n "${GPU:-}" ]]; then
    DEV="$GPU"
else
    DEV="$(nvidia-smi --query-gpu=index,memory.used --format=csv,noheader,nounits \
        | sort -t',' -k2 -n | head -1 | cut -d',' -f1 | tr -d ' ')"
    [[ -z "$DEV" ]] && DEV=0
fi

echo "[run_docker] 使用 GPU $DEV, 镜像 $IMAGE" >&2

# 无参数 -> 交互 shell (-t); 有参数 -> 跑命令并把 stdin 接 /dev/null。
if [[ $# -eq 0 ]]; then
    exec docker run --rm -it --gpus all \
        -e NVIDIA_DRIVER_CAPABILITIES=all \
        -e CUDA_VISIBLE_DEVICES="$DEV" \
        -e GENESIS_FORCE_MONOLITH_SOLVER=1 \
        -e MPLCONFIGDIR=/tmp/mpl \
        -e NUMBA_CACHE_DIR=/tmp/genesis-numba \
        "${HF_ARGS[@]}" \
        -e LOCAL_USER_ID="$(id -u)" -e LOCAL_GROUP_ID="$(id -g)" \
        -v "$REPO":/workspace/Uni-Genesis \
        -w /workspace/Uni-Genesis --shm-size=16gb \
        "$IMAGE" bash
else
    exec docker run --rm -i --gpus all \
        -e NVIDIA_DRIVER_CAPABILITIES=all \
        -e CUDA_VISIBLE_DEVICES="$DEV" \
        -e GENESIS_FORCE_MONOLITH_SOLVER=1 \
        -e MPLCONFIGDIR=/tmp/mpl \
        -e NUMBA_CACHE_DIR=/tmp/genesis-numba \
        "${HF_ARGS[@]}" \
        -e LOCAL_USER_ID="$(id -u)" -e LOCAL_GROUP_ID="$(id -g)" \
        -v "$REPO":/workspace/Uni-Genesis \
        -w /workspace/Uni-Genesis --shm-size=16gb \
        "$IMAGE" "$@" < /dev/null
fi
