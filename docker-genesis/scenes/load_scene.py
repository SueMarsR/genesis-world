#!/usr/bin/env python
"""从 scenes.toml 注册表加载 Marble 场景到 Genesis 作为静态可碰撞场景。

用法 (库):
    from scenes.load_scene import add_scene
    scene = gs.Scene(...)
    ent = add_scene(scene, "industrial_warehouse")
    scene.build()

用法 (命令行冒烟测试, 通过 run_genesis.sh):
    ./run_genesis.sh docker-genesis/scenes/load_scene.py industrial_warehouse

冒烟测试会: gs.init -> 建场景 -> 加载指定场景 -> build -> 跑几步, 确认
GLB 能作为 fixed 碰撞刚体载入而不报错, 并打印 AABB 等几何信息。
"""
import os
import sys

try:
    import tomllib  # Python 3.11+
except ModuleNotFoundError:  # pragma: no cover
    import tomli as tomllib

import genesis as gs

_TOML = os.path.join(os.path.dirname(os.path.abspath(__file__)), "scenes.toml")


def load_registry(path=_TOML):
    """读取 scenes.toml, 返回 {scene_name: {field: value}}。"""
    with open(path, "rb") as f:
        return tomllib.load(f)


def get_scene_cfg(name, path=_TOML):
    reg = load_registry(path)
    if name not in reg:
        raise KeyError(f"场景 {name!r} 不在注册表中。可用: {sorted(reg)}")
    cfg = reg[name]
    glb = cfg["glb"]
    if not os.path.exists(glb):
        raise FileNotFoundError(f"场景 {name!r} 的 GLB 不存在: {glb}")
    return cfg


def add_scene(scene, name, path=_TOML, **overrides):
    """把注册表中的场景作为 morph 加入 Genesis scene, 返回创建的 entity。

    overrides 可覆盖 toml 中任意字段 (如 pos=(0,0,0), scale=2.0)。
    坐标系: 不传 euler/quat —— GLB 由 Genesis 自动从 Y-up 转 Z-up。
    """
    cfg = get_scene_cfg(name, path)
    morph_kwargs = dict(
        file=cfg["glb"],
        fixed=bool(cfg.get("fixed", True)),
        collision=bool(cfg.get("collision", True)),
        convexify=bool(cfg.get("convexify", False)),
        decimate=bool(cfg.get("decimate", False)),
        scale=float(cfg.get("scale", 1.0)),
    )
    morph_kwargs.update(overrides)
    return scene.add_entity(morph=gs.morphs.Mesh(**morph_kwargs))


def _smoke(name):
    gs.init(backend=gs.gpu, precision="32")
    scene = gs.Scene(
        sim_options=gs.options.SimOptions(dt=0.01),
        show_viewer=False,
    )
    ent = add_scene(scene, name)
    scene.build()
    print(f"[load_scene] {name!r} 已加载并 build 成功。")
    for _ in range(5):
        scene.step()
    print(f"[load_scene] 跑了 5 步无报错。entity={ent}")


if __name__ == "__main__":
    target = sys.argv[1] if len(sys.argv) > 1 else "industrial_warehouse"
    _smoke(target)
