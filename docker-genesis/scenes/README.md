# Marble 场景导入 (Scenes)

把 Marble (World Labs) 生成的 collision mesh GLB 导入 Genesis 作为**静态可碰撞场景**。

## 文件组织

| 位置 | 内容 | 进 git |
|------|------|--------|
| `/nvme2/matianyi/uni-genesis/marble_scenes/` | 原始 GLB + 元数据 (大文件) | 否 |
| `docker-genesis/scenes/` (本目录) | 注册表 + 加载脚本 (可复现) | 是 |

大文件区布局见 `/nvme2/matianyi/uni-genesis/marble_scenes/MANIFEST.md`。

## 本目录文件

- **`scenes.toml`** — 场景注册表。场景名 → GLB 绝对路径 + 加载参数。新增场景在这里加一段。
- **`load_scene.py`** — 读注册表，把场景作为 `gs.morphs.Mesh` 加入 Genesis。库函数 `add_scene(scene, name)`，也可命令行冒烟测试。
- **`inspect_glb.py`** — 不依赖 trimesh 探查 GLB 结构 (面数/bbox/材质)，用于新场景填元数据。

## 用法

### 在仿真脚本里加载场景
```python
import sys; sys.path.insert(0, "/home/matianyi/Uni-Genesis/docker-genesis")
import genesis as gs
from scenes.load_scene import add_scene

gs.init(backend=gs.gpu)
scene = gs.Scene(show_viewer=False)
warehouse = add_scene(scene, "industrial_warehouse")   # 静态碰撞场景
robot = scene.add_entity(gs.morphs.MJCF(file="xml/franka_emika_panda/panda.xml"))
scene.build()
```

### 冒烟测试 (确认 GLB 能加载)
```bash
./run_genesis.sh docker-genesis/scenes/load_scene.py industrial_warehouse
```

### 探查一个新 GLB
```bash
python3 docker-genesis/scenes/inspect_glb.py /path/to/new_scene.glb
```

## 关键约定 (踩过的坑)

1. **坐标系自动处理**：GLB 是 Y-up，Genesis 是 Z-up。`gs.morphs.Mesh` 对 GLB/GLTF **自动旋转** Y-up→Z-up (见 `genesis/options/morphs.py` 的 `_resolve_zup`)。
   - **不要**手动设 `euler`/`quat` 去转坐标系 → 会双重旋转。
   - **不要**对 GLB 设 `file_meshes_are_zup=True` → 不支持，会被警告并强制改回。

2. **碰撞参数**：凹形房间/仓库做碰撞，必须 `convexify=False`，否则被凸分解填成实心凸包 (墙/门/楼梯消失)。`decimate=False` 保留细节 (convexify=False 时本就默认 False)。

3. **静态场景**：`fixed=True` 固定刚体。

4. **不需要 processed 转换**：静态碰撞用途下 Genesis 直接加载 raw GLB，`processed/` 仅在未来需要 visual 版/轻量代理时才用。

5. **首次加载很慢 (已实测)**：156k 面的 GLB 第一次加载时 Genesis 要建碰撞 SDF —— 在 H20 上实测 **~30 分钟**、占 >20GB RAM (会先把网格补成水密, 156k→500k 面)。**这是正常的，不是卡死**。之后 Genesis 缓存编译 kernel，同一场景再加载就快。若清缓存或换 GLB 需重新付这个时间。嫌慢就在 `scenes.toml` 设 `decimate = true` + `decimate_face_num`。

## 新增一个场景

1. 把 GLB 放到 `/nvme2/.../marble_scenes/raw/<scene>/`
2. `python3 docker-genesis/scenes/inspect_glb.py <glb>` 看几何
3. 在 `scenes.toml` 加一段；在 `processed/<scene>/meta.json` 记元数据；更新 MANIFEST.md
4. `./run_genesis.sh docker-genesis/scenes/load_scene.py <scene>` 冒烟测试
