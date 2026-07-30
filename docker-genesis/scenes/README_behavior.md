# BEHAVIOR-1K 场景导入 Genesis (解密 + JSON 组装)

把 StanfordVL BEHAVIOR-1K / OmniGibson 的整场景 (如 `Rs_int`) 在 Genesis 里加载并用
noVNC 实时查看。**端口 6090**, 与 IndustryNav/EQA 查看器 (6080) 区分, 可同时运行。

## 资产位置 (宿主)

```
/nvme2/matianyi/uni-genesis/behavior-1k/
  ├── omnigibson.key                       Fernet 解密密钥
  ├── behavior-1k-assets/
  │     ├── objects/<类别>/<模型>/usd/<模型>.encrypted.usd   单物体 (加密)
  │     └── scenes/<场景名>/json/<场景>_best.json            场景实例表 (纯 JSON)
  └── omnigibson-robot-assets/             机器人资产
```

## 这些场景的特点 (关键)

- **BEHAVIOR 场景没有合并 USD**, 只有一份 JSON 实例表: 列出 80 来个物体, 每个给出
  `category/model/scale` 和位姿 (`pos` + 四元数 `ori`, **xyzw**)。
- 所有物体 USD 是 **Fernet 加密** 的 (`*.encrypted.usd`, `gAAAAA...` 开头), Genesis
  读不了 —— 必须先解密成明文 `<模型>.usd`。
- 坐标系是 **Z-up**, 与 Genesis 一致, 不用手动旋转。
- 实例 `scale` 多为 **非均匀** (各轴不同, Rs_int 里 53/80)。Genesis 原生 USD 解析器
  只支持标量缩放 —— 本仓库已打补丁支持 3 向量缩放 (见下「补丁」)。

## 三步走

```bash
# 1) 解密该场景引用的全部物体模型 (在宿主跑, 只需 cryptography, 不用 Genesis)
python /nvme2/matianyi/uni-genesis/decrypt_behavior_usd.py --scene Rs_int

# 2) (可选) 先无头校验加载管道
docker-genesis/scenes/run_behavior_viewer.sh Rs_int --no-viewer    # 见脚本注释

# 3) 起 noVNC 实时查看器 (端口 6090)
docker-genesis/scenes/run_behavior_viewer.sh Rs_int
# 浏览器: http://<server-ip>:6090/vnc.html   (SSH -L 6090:localhost:6090 转发后)
```

`view_behavior_scene.py --assemble <场景>` 读 JSON → 逐物体解析明文 USD →
`scene.add_entity(gs.morphs.USD(file=..., pos=..., quat=wxyz, scale=..., fixed=...))`
→ `build()` → 推流到 :6090。

四元数: JSON 是 **xyzw**, Genesis morph 要 **wxyz**, 脚本里重排。

## 常用参数

- `--all-fixed` (脚本默认): 所有实体固定, 加载最稳、画面完整 (静态展示推荐)。
- `--no-ceiling`: 组装时排除 `ceilings_*`, 俯视看内部更清楚。
- `--limit N`: 只放前 N 个实体, 调试用。
- 换场景: `run_behavior_viewer.sh restaurant_diner` (先对该场景跑 decrypt)。

## 补丁: USD 解析器支持非均匀缩放

Genesis 原生 `genesis/utils/usd/{usd_rigid_entity,usd_geometry}.py` 假设 `morph.scale`
是标量, 遇到 3 向量会 `float - tuple` 报错。本仓库改为:
- `usd_geometry.py`: 3 向量时几何变换右乘 `diag(scale)`, 平移逐轴缩放。
- `usd_rigid_entity.py`: 位姿逐轴缩放; 惯量量纲对非均匀缩放无良好定义, 退化为等效
  均匀标量 (几何均值) —— 对 `fixed` 实体无影响, 对可动实体仅为近似。

## 性能 / 坑

- Xvfb 下是**软件 GL (llvmpipe, CPU)**, 80 实体的整场景渲染较慢; 物理仍在 GPU。
  `PYOPENGL_PLATFORM=glx` 在软件栈下会回退到 pyglet, 属正常。
- 首次 `build()` 要编译仿真核 + 建网格缓存, 约 2 分钟 (见 build 日志)。
- `omniverse-kit not found` / inertia 警告可忽略, 几何照常加载。
- 端口由 `/viewer_entry.sh` 的 `NOVNC_PORT/VNC_PORT/DISPLAY_NUM` 控制, 脚本已设
  6090/5910/:98。

相关 memory: [[behavior-1k-genesis-import]] (下载+解密管道), [[genesis-novnc-viewer]] (显示链)。
```
