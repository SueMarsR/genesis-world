# BEHAVIOR-1K 场景导入 Genesis — 实施报告 (Rs_int)

> 把 StanfordVL BEHAVIOR-1K / OmniGibson 的整场景 `Rs_int`（单层公寓，80 个物体）
> 在 Genesis 里加载、组装并通过 noVNC 在**独立端口 6090** 实时展示。
> 日期: 2026-06-16 · 容器: `genesis-usd:h20` · GPU: H20-3e

---

## 1. 如何 load

### 1.1 数据形态（为什么需要两步预处理）

- **物体 USD 是 Fernet 加密**的 `*.encrypted.usd`（`gAAAAA...` token），Genesis 读不了
  （`Failed to open layer`）。许可要求第三方美术内容加密分发。
- **场景没有合并 USD**，只有一份 JSON 实例表 `scenes/<场景>/json/<场景>_best.json`：
  列出 80 个物体，每个给出 `category / model / scale` 和位姿。

| 字段 | 来源（JSON 路径） |
|---|---|
| category / model / scale / fixed_base | `objects_info.init_info[name].args` |
| pos | `state.registry.object_registry[name].root_link.pos` |
| ori（四元数 **xyzw**） | `state.registry.object_registry[name].root_link.ori` |

### 1.2 三步走

```bash
# 1) 解密该场景引用的全部物体模型（宿主跑，只需 cryptography，无需 Genesis）
#    Rs_int: 80 实例 → 60 个唯一模型
python /nvme2/matianyi/uni-genesis/decrypt_behavior_usd.py --scene Rs_int

# 2) （可选）无头校验加载管道
docker-genesis/scenes/run_behavior_viewer.sh Rs_int --no-viewer

# 3) 起 noVNC 实时查看器（端口 6090）
docker-genesis/scenes/run_behavior_viewer.sh Rs_int
```

浏览器（SSH 转发 `-L 6090:localhost:6090` 后）打开
`http://localhost:6090/vnc.html` → Connect。

### 1.3 组装器原理

`view_behavior_scene.py --assemble <场景>`：

1. 读 `_best.json`，解析每个实例的 `(category, model, scale, pos, quat, fixed)`。
2. **四元数重排**：JSON 是 `xyzw`，Genesis morph 要 `wxyz` → `(w,x,y,z)=(ori[3],ori[0..2])`。
3. 逐物体 `scene.add_entity(gs.morphs.USD(file=明文USD, pos=, quat=, scale=, fixed=))`。
4. 结构件（`walls/floors/ceilings/door/window/...`）+ `--all-fixed` → 全部固定。
5. `scene.build()` → `while True: scene.step()` 推流到 noVNC。

坐标系：BEHAVIOR 是 **Z-up**，与 Genesis 一致，**不要**手动旋转。

### 1.4 常用参数

| 参数 | 作用 |
|---|---|
| `--all-fixed`（脚本默认） | 全部实体固定，加载最稳、画面完整 |
| `--no-ceiling` | 排除 `ceilings_*`，俯视看内部 |
| `--limit N` | 只放前 N 个，调试用 |
| `--no-viewer` | 只解析+build+步进 5 帧，CI/校验用 |

---

## 2. 注意事项

1. **必须先解密**：未解密的场景跑组装器会报"缺明文 USD"，脚本会提示
   `decrypt_behavior_usd.py --scene <场景>`。
2. **`BEHAVIOR_ROOT` 指向 assets 子目录**：真实根是
   `/behavior-1k/behavior-1k-assets`（不是 `/behavior-1k`），否则找不到 `scenes/`。
   脚本已设好。
3. **headless 校验也要 `--entrypoint /viewer_entry.sh`**：Genesis rasterizer 即使
   `show_viewer=False` 也要 X display，`viewer_entry.sh` 起 Xvfb :98 才不报
   `NoSuchDisplayException`。
4. **端口隔离**：本场景用 **6090**（VNC 5910 / DISPLAY :98），与 IndustryNav/EQA 的
   6080/6081 完全分开，可同时运行。端口由 `/viewer_entry.sh` 的
   `NOVNC_PORT/VNC_PORT/DISPLAY_NUM` 覆盖。
5. **软件 GL**：Xvfb 下是 llvmpipe（CPU）渲染，`PYOPENGL_PLATFORM=glx` 会回退到
   pyglet，属正常；物理仍在 GPU。

---

## 3. GPU / 资源占用（实测 Rs_int, 80 实体）

| 指标 | 实测值 |
|---|---|
| **显存** | **~7.8 GB**（单进程，H20-3e 143 GB 卡上占用极小） |
| GPU 利用率 | 24–30%（物理步进，软件渲染不占 GPU） |
| CPU | ~300%（≈3 核，软件 GL 渲染吃 CPU） |
| 容器 RSS | ~2 GB |
| 渲染帧率 | **~48 FPS** |
| 首次 build | ~2 分钟（编译仿真核 ~90s + 建网格缓存） |

> 选卡：`run_behavior_viewer.sh` 自动挑当前显存占用最低的 GPU
> （`nvidia-smi ... | sort -k2 -n | head -1`）。本次落在物理 index 6。
> 显存占用低（~8 GB），可与其它任务共卡。

---

## 4. 存在问题及后续纠错方法

### 4.1 非均匀缩放 → 已打补丁（关键）

- **问题**：BEHAVIOR 实例多为非均匀 scale（Rs_int 里 **53/80**，最大轴差 2.17）。
  Genesis 原生 USD 解析器假设 `morph.scale` 是标量，遇 3 向量直接
  `unsupported operand type(s) for -: 'float' and 'tuple'`，**80/80 全失败**。
- **纠错（已实施）**：改两处使其支持 3 向量缩放——
  - `genesis/utils/usd/usd_geometry.py`：几何变换右乘 `diag(scale)`，平移分量逐轴缩放。
  - `genesis/utils/usd/usd_rigid_entity.py`：位姿逐轴缩放；惯量量纲对非均匀缩放无良好
    定义，退化为等效均匀标量（几何均值）——对 `fixed` 实体无影响，对可动实体仅近似。
- **⚠ 再应用**：`pip install -U genesis` 会覆盖这两个文件，需重打补丁（同
  SM90 fatbin 修复的再应用模式）。校验方式：`--assemble Rs_int --no-viewer`，期望
  "放置 80, 解析失败 0"。

### 4.2 个别物体用不支持的参数化图元

- **问题**：少数物体含 USD `Cone` 等参数化图元（如 `acetone_atomizer`），Genesis 报
  `Unsupported geometry type: Cone`。
- **纠错**：组装器对单物体异常 **try/except 跳过不致命**，并打印
  `[skip] <name> (<cat>/<model>): <err>`，其余物体照常加载。Rs_int 未触发。

### 4.3 自碰撞过滤警告（非错误）

- 大场景里 `build()` 会打印 "Filtered out geometry pairs causing self-collision"，
  这是 Genesis 在中性位姿下自动过滤重叠碰撞对，**正常**，不影响展示。
  如需精细碰撞可调 `decompose_robot_error_threshold` 或给专用碰撞网格。

### 4.4 软件渲染慢

- **问题**：Xvfb 软件 GL，大场景渲染受限于 CPU。
- **纠错/缓解**：`--no-ceiling` 减网格；`--limit N` 调试；纯看物理用 `--no-viewer`。
  Rs_int 在 ~48 FPS 可流畅展示。

### 4.5 inertia / omniverse-kit 警告

- "Ignoring center of mass / inertia matrix"、"omniverse-kit not found"
  均可忽略，**几何照常加载**。

---

## 5. 文件清单（本次改动）

| 文件 | 类型 | 说明 |
|---|---|---|
| `docker-genesis/scenes/view_behavior_scene.py` | 改 | 新增 `--assemble` 整场景组装路径 |
| `docker-genesis/scenes/run_behavior_viewer.sh` | 新 | 6090 端口启动器 |
| `docker-genesis/scenes/README_behavior.md` | 新 | 使用文档 |
| `docker-genesis/scenes/REPORT_behavior_Rs_int.md` | 新 | 本报告 |
| `genesis/utils/usd/usd_geometry.py` | 改 | 非均匀（3 向量）缩放补丁 |
| `genesis/utils/usd/usd_rigid_entity.py` | 改 | 非均匀缩放补丁（位姿逐轴 / 惯量等效标量） |

宿主侧脚本（不在本仓库，在 `/nvme2/matianyi/uni-genesis/`）：
`download_behavior_1k.py`、`decrypt_behavior_usd.py`。
