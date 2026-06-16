# Genesis 启动指南 (本机 H20 / SM90)

本机: 阿里云 Linux 3, glibc 2.32, 8× NVIDIA H20-3e (SM90), CUDA 12.8, 驱动 570.133.20。
GPU 与 vLLM 共享 —— **务必指定显卡**, 0/1 号卡常被占满, 优先用 2-7 号。

提供两个一键启动脚本, 都会自动选空闲卡并设好必需的环境变量。

---

## 方式一: 宿主机 venv —— 纯物理仿真 (最快, 日常用这个)

```bash
./run_genesis.sh your_script.py [参数...]   # 跑脚本
./run_genesis.sh                            # 进交互 Python
GPU=3 ./run_genesis.sh your_script.py       # 手动指定 GPU 3
```

> `your_script.py` 只是**占位符** —— 把它换成你要跑的真实 Python 脚本路径(相对 repo 根)。
> 现成可跑的有:
> - `examples/` 下的官方示例:`examples/smoke.py`、`examples/elastic_dragon.py`、
>   `examples/hibernation.py`,以及 `rigid/`、`rendering/`、`manipulation/`、`tutorials/` 等子目录。
> - `docker-genesis/` 下的项目脚本:`smoke_test.py`(冒烟)、`preview_platform.py`(出图/视频)、
>   `convert_*.py` / `*_to_viewer.py`(仿真转 viewer 管线)。
>
> 例:`./run_genesis.sh examples/smoke.py`

脚本自动做了两件**必须**的事:
- `GENESIS_FORCE_MONOLITH_SOLVER=1` —— 绕开 H20/SM90 上会崩溃 (CUDA error 200) 的分解式约束求解器。
- `CUDA_VISIBLE_DEVICES` —— 默认自动挑显存占用最低的一张卡; 用 `GPU=N` 覆盖。

能力: 刚体仿真、4096 并行环境、pyrender 光栅渲染、Madrona 批渲染。
**不含**: pyuipc (可变形体 / IPC 求解器)、LuisaRender / Nyx 路径追踪 (这些要用 Docker)。

> ⚠️ **凡是用到 IPC 求解器的脚本 (如 `examples/IPC_Solver/*.py`) 不能用本方式跑。**
> IPCCoupler 需要 `uipc` 模块 (PyPI 包 `pyuipc`),而 `pyuipc` 的 wheel 都要 glibc ≥ 2.34,
> 本机 glibc 2.32 **装不上** —— 在 venv 里跑会报
> `ImportError: Python module 'uipc' is required ... pip install pyuipc`。
> 这个提示有误导性:**照着 `pip install pyuipc` 装是装不上的**,只能改用方式二 (Docker)。
> 另一个信号: 此时它还会 fall back 到 `backend gs.cpu` (Xeon),根本没上 GPU。

> 写脚本时**先 `import genesis as gs` 再 `gs.init()`**, 不要直接 import 子模块 ——
> `gs.qd_float` 这类 dtype 是 `gs.init()` 时才注入顶层的。

冒烟验证:

```bash
./run_genesis.sh docker-genesis/smoke_test.py
```

> 这脚本是给 Docker 写的,在 venv 里跑会把 `gs_nyx` / `uipc` 两项报 FAIL —— **这是正常的**
> (venv 不含可变形体/Nyx),只看 `rigid sim` 那行 OK 即可。

---

## 方式二: Docker —— 渲染 / 可变形体 / 光追

需要 pyuipc (可变形体 / IPC)、LuisaRender 路径追踪时用。镜像 `genesis-dev:h20` (glibc 2.39)。
例: IPC 示例就要走这条路 ——
`GPU=3 ./run_docker.sh python examples/IPC_Solver/ipc_objects_falling.py`。
Genesis 是**挂载而非打包进镜像** —— host 上改代码容器里即时生效。

```bash
./run_docker.sh                                       # 进容器交互 shell
./run_docker.sh python docker-genesis/luisa_test.py   # 跑脚本 (路径相对 repo 根)
GPU=3 ./run_docker.sh python ...                      # 手动指定 GPU
```

脚本自动处理了那条又长又易错的 `docker run`:
- `-i` + `< /dev/null` —— LuisaRender 的 NVRTC shader 编译器要读 stdin, 否则 abort。
- `--gpus all` + `NVIDIA_DRIVER_CAPABILITIES=all` —— 注入 Vulkan/EGL 能力 (compose 的 `deploy.resources` 不注入这些)。
- 以宿主用户身份运行, 挂载文件保持 host 所有权。

验证脚本 (均通过):
- `docker-genesis/smoke_test.py` —— 仿真 + gs_nyx / uipc 导入。
- `docker-genesis/render_test.py` —— pyrender + Madrona, 输出 `render_out/{pyrender,madrona_batch}.png`。
- `docker-genesis/luisa_test.py` —— LuisaRender 路径追踪, 输出 `render_out/luisa_raytrace.png`。

> **Nyx 路径追踪在本机不可用** —— 在 `libnvidia-eglcore` 里 segfault (上游 bug, 见
> `docker-genesis/NYX_BUG_REPORT.md`)。要路径追踪用 **LuisaRender**。

### 跑 IPC 求解器示例 (可变形体 / 接触)

IPC 示例 (`examples/IPC_Solver/*.py`) 要用**专用镜像 `genesis-ipc:h20`** + 离线 HF cache:

```bash
# 镜像只需构建一次 (增量层, 秒级):
docker build -f docker-genesis/Dockerfile.ipc -t genesis-ipc:h20 .

# 用 IMAGE= 切到 IPC 镜像跑:
IMAGE=genesis-ipc:h20 GPU=3 ./run_docker.sh python examples/IPC_Solver/ipc_objects_falling.py
```

两个坑已分别处理好:
- **quadrants 版本**:基础镜像 `genesis-dev:h20` baked 的 quadrants 太旧 (0.8.0),而源码的
  约束求解器用了 `qd.ndrange(..., axes=...)` → build 时报 `ndrange() got an unexpected
  keyword argument 'axes'`。`Dockerfile.ipc` 在基础镜像上 force-reinstall `quadrants==1.0.2` 修掉。
- **资产离线**:示例用 `snapshot_download` 从 HuggingFace 拉网格,容器**无外网**
  (`Network is unreachable`)。`run_docker.sh` 已自动把宿主 `~/.cache/huggingface` 只读挂进容器
  并设 `HF_HUB_OFFLINE=1`,资产已在宿主 cache 里 → 离线命中,无需联网。
- **脚本侧**:IPC 的 `Plane` 必须 `material=gs.materials.Rigid(coup_type="ipc_only")`
  (默认 rigid coup_type 会被 IPC 拒绝)。`ipc_objects_falling.py` 已改好,可作为写法参考。

> IPC 在本机跑 **CPU 后端** (示例脚本 `gs.init(backend=gs.cpu)` 写死,上游如此),`GPU=N` 只
> 影响选卡不改后端;~14–18 FPS 属正常。

镜像未构建时:

```bash
cd docker-genesis && docker compose build
```

LuisaRender 从源码编译、OIDN/NVCOMP 预下载等完整流程见 `docker-genesis/README.md`。

---

## 方式三: Docker + noVNC —— 实时 3D viewer (远程浏览器查看)

本机**无显示器** (`$DISPLAY` 空、无 Xvfb、sudo 要密码),所以 Genesis 的实时 viewer
(`show_viewer=True`) 不能直接弹窗。这条路在容器里起一个虚拟屏把 viewer 画出来,经
noVNC 推成网页,你在**本地浏览器** (Mac/Win/Linux 都行) 里实时看 + 鼠标交互。
镜像 `genesis-viewer:h20` (增量层,`FROM genesis-dev:h20`)。

链路: `Genesis viewer (GLX) → Xvfb :99 → x11vnc :5900 → noVNC :6080 → 浏览器`。

### 完整流程 (实测 2026-06-13)

**① 起带 viewer 的脚本** —— 脚本里 scene 必须 `show_viewer=True`。两种起法:

```bash
# (a) 前台交互式 (脚本跑完即退);适合自己边看边等
GPU=3 ./run_viewer.sh python examples/viewer_plugin/mouse_interaction.py

# (b) 后台常驻 (推荐给"起着我去浏览器连"的场景)。run_viewer.sh 用 -it 需 TTY,
#     后台要用 docker run -d 直接起:
docker run -d --rm --gpus all --name genesis-viewer \
  --entrypoint /viewer_entry.sh -p 6080:6080 \
  -e NVIDIA_DRIVER_CAPABILITIES=all -e CUDA_VISIBLE_DEVICES=2 \
  -e GENESIS_FORCE_MONOLITH_SOLVER=1 -e DISPLAY=:99 -e PYOPENGL_PLATFORM=glx \
  -e MPLCONFIGDIR=/tmp/mpl -e NUMBA_CACHE_DIR=/tmp/genesis-numba \
  -e LOCAL_USER_ID="$(id -u)" -e LOCAL_GROUP_ID="$(id -g)" \
  -v "$PWD":/workspace/Uni-Genesis -w /workspace/Uni-Genesis --shm-size=16gb \
  genesis-viewer:h20 python examples/viewer_plugin/mouse_interaction.py
```

确认起来了 (应看到 `Xvfb up` / `Building scene` / noVNC 返回 HTTP 200):

```bash
docker logs genesis-viewer 2>&1 | grep -iE 'viewer\]|Building scene|error'
curl -s -o /dev/null -w 'noVNC HTTP %{http_code}\n' http://localhost:6080/vnc.html
```

**② 在本地 (Mac) 做 SSH 端口转发** —— 你是 SSH 连进来的,这是最通用的方式
(不依赖内网能否直连)。在 **Mac 终端**新开一个窗口,保持它开着:

```bash
ssh -L 6080:localhost:6080 matianyi@<你SSH登服务器的地址>
```

**③ 在 Mac 浏览器打开**,点 **Connect** (无密码):

```
http://localhost:6080/vnc.html
```

> 若 Mac 与服务器同内网,可跳过 ② 直接开 `http://10.0.0.132:6080/vnc.html`
> (10.0.0.132 是本机 LAN IP)。SSH 转发对经跳板/公网的情况都通用,优先用它。

**④ 用完停容器** (`--rm` 会自动清理):

```bash
docker stop genesis-viewer
```

### 现成可交互的示例

| 脚本 | 看到什么 / 怎么玩 |
|---|---|
| `examples/viewer_plugin/mouse_interaction.py` | 1 球 + 6 方块,**鼠标拖动**物体;ESC 退出。CPU 后端,可无限运行 |
| `examples/gui/imgui_joint_control.py` | ImGui 面板拖滑条控制关节 |
| `examples/drone/interactive_drone.py` | 键盘操控无人机 |

> ⚠️ **`examples/smoke.py` 不能用这条路** —— 它 `show_viewer=False`,是烟雾流体仿真,
> 只把密度场切片导出成 `examples/video/*.png`,**不开 viewer 窗口**,浏览器里没画面。
> 要看烟雾结果走"出 PNG/视频下载"那条路,不走 noVNC。

### IPC 仿真也能实时看 (一条命令)

IPC 示例 (`examples/IPC_Solver/*.py`) 自带 `-v/--vis` 开关 (`show_viewer=args.vis`),
直接用 `run_viewer.sh` + `--vis` 就能边算边看 —— **不用 `run_docker.sh`,也不用 IPC 专用镜像**:

```bash
GPU=3 ./run_viewer.sh python examples/IPC_Solver/ipc_objects_falling.py --vis
# 再 ssh -L 6080:localhost:6080 ... + 浏览器 http://localhost:6080/vnc.html
```

为什么一个命令就够:`genesis-viewer:h20` 是 `genesis-ipc:h20` 的**超集** (含 quadrants 1.0.2
+ uipc + 显示栈);`run_viewer.sh` 已加上和 `run_docker.sh` 一样的 **HF 离线 cache 挂载**,
所以 IPC 脚本的 `snapshot_download` 离线命中宿主 `~/.cache/huggingface`,无需外网。

要点:
- **必须加 `--vis`** —— 脚本默认 `False`,不加则 `show_viewer=False`,浏览器无画面。
- **IPC 是 CPU 后端** (脚本 `gs.init(backend=gs.cpu)` 写死),`GPU=N` 只选卡不改后端;
  叠加 viewer 的 llvmpipe 软件 GL,实时帧率很低 (实测 ~2.3 FPS) —— **正常,不是 bug**。
- 脚本 `horizon=100` 步跑完即退、viewer 窗口随之关闭。想"停在最后一帧多看"需自行在
  step 循环后加等待 (本流程不改上游脚本)。

### 要点 / 局限

- `run_viewer.sh` / 上面的 docker run 都钉死 `PYOPENGL_PLATFORM=glx`:viewer 默认会先试
  EGL,但 EGL 是**离屏** context,x11vnc 抓不到 → 浏览器黑屏。必须走 GLX 开在屏窗口。
- 同 IPC 镜像一样,`Dockerfile.viewer` 也把 `quadrants` force-reinstall 到 **1.0.2**
  (基础镜像 baked 的 0.8.0 会撞上面那个 `ndrange ... axes` 报错)。
- **Xvfb 下是软件 GL (llvmpipe, CPU 渲染)**:简单场景流畅 (~100 FPS),复杂/大批量
  场景会掉帧。**物理仍在 GPU 上跑**,只有 viewer 光栅化用 CPU。要 GPU 加速 GLX
  需 VirtualGL+EGL (未做,不够再上)。
- viewer 自测: `./run_viewer.sh python docker-genesis/viewer_selftest.py`
  (建窗口 + 跑 120 帧,打印 `PASS` 即链路正常)。

### 镜像未构建时

增量层,apt 装显示栈 + force-reinstall quadrants;首次因国际源较慢 (apt ~20min,
quadrants pip 那步若先撞 pypi.org 超时再回退 aliyun 会更久):

```bash
docker build -f docker-genesis/Dockerfile.viewer -t genesis-viewer:h20 ./docker-genesis
```

新增文件 (全是新增,不动 `genesis-dev:h20` 与现有两个启动脚本,零回归):
`docker-genesis/Dockerfile.viewer`、`docker-genesis/viewer_entry.sh`、
`run_viewer.sh`、`docker-genesis/viewer_selftest.py`。

---

## 常见坑速查

| 现象 | 原因 / 解法 |
|---|---|
| `ImportError: ... 'uipc' is required ... pip install pyuipc` | IPC 脚本用了 `run_genesis.sh`(venv 无 pyuipc 且本机装不上);改用 `run_docker.sh` |
| `ndrange() got an unexpected keyword argument 'axes'` | 容器 quadrants 太旧;IPC 要用 `IMAGE=genesis-ipc:h20`(见上面 IPC 小节) |
| `httpx/httpcore ConnectError: Network is unreachable` (snapshot_download) | 容器无外网;`run_docker.sh` 会挂宿主 HF cache 离线读,确保资产已在 `~/.cache/huggingface` |
| IPC 脚本报 `Plane ... only 'ipc_only' is supported` | IPC 的 Plane 要 `material=Rigid(coup_type="ipc_only")` |
| `CUDA error 200 (INVALID_SOURCE)` 在 scene.step | 没设 `GENESIS_FORCE_MONOLITH_SOLVER=1` (用启动脚本即可) |
| `module 'genesis' has no attribute 'qd_float'` | 在 `gs.init()` 前直接 import 了子模块; 先 init |
| 显存不足 / 卡很慢 | 撞上了 vLLM 占用的 0/1 号卡; 用 `GPU=N` 选 2-7 |
| LuisaRender `Failed to read filename size from stdin` | docker 没加 `-i` (用 run_docker.sh 即可) |
| 想看实时 3D viewer / `Cannot connect to display` | 本机无显示器;走方式三 `run_viewer.sh` + 浏览器 noVNC |
| 浏览器开了 noVNC 但画面空白 | viewer 走了 EGL 离屏 context;`run_viewer.sh` 已钉 `PYOPENGL_PLATFORM=glx` 修掉 |
| `git pull` 后物理又崩了 | monolith solver 补丁被覆盖, 重新应用 (见下) |

`git pull` 后若 `genesis/engine/solvers/rigid/rigid_solver.py` 的 monolith 补丁丢失,
需重新加回 (约 466 行处, 让 `GENESIS_FORCE_MONOLITH_SOLVER=1` 时 `prefer_decomposed_solver=0`)。
