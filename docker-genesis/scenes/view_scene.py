#!/usr/bin/env python
"""在 noVNC viewer 里实时查看 scenes.toml 注册表中的 Marble 场景。

用法 (在 genesis-viewer:h20 容器内, DISPLAY=:99 / PYOPENGL_PLATFORM=glx):
    python docker-genesis/scenes/view_scene.py industrial_warehouse

与 load_scene._smoke 的区别: show_viewer=True, 配好相机看向场景中心,
并无限步进, 这样可以在 http://localhost:6080/vnc.html 里实时观看。
"""
import os
import sys

import numpy as np
import genesis as gs

# 复用注册表加载逻辑
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from load_scene import add_scene, get_scene_cfg  # noqa: E402


def main(name):
    cfg = get_scene_cfg(name)
    print(f"[view_scene] 加载场景 {name!r}: {cfg['glb']}", flush=True)

    gs.init(backend=gs.gpu, precision="32")

    scene = gs.Scene(
        sim_options=gs.options.SimOptions(dt=0.01),
        viewer_options=gs.options.ViewerOptions(
            camera_pos=(40.0, 40.0, 25.0),
            camera_lookat=(0.0, 0.0, 2.0),
            camera_fov=45,
            max_FPS=30,
        ),
        show_viewer=True,
    )

    ent = add_scene(scene, name)
    scene.build()
    print(f"[view_scene] build 成功, entity={ent}. 进入实时步进, 浏览器打开 viewer 观看。", flush=True)

    step = 0
    while True:
        scene.step()
        step += 1
        if step % 300 == 0:
            print(f"[view_scene] step={step}", flush=True)


if __name__ == "__main__":
    target = sys.argv[1] if len(sys.argv) > 1 else "industrial_warehouse"
    main(target)
