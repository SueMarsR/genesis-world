#!/usr/bin/env python
"""在 Genesis 里加载 / 查看 BEHAVIOR-1K 资产 (单个物体或整场景)。

资产位置 (宿主): /nvme2/matianyi/uni-genesis/behavior-1k
  ├── omnigibson.key            Fernet 解密密钥
  ├── objects/<类别>/<模型>/    单个物体, 每个含 usd/<模型>.usd
  ├── scenes/<场景名>/          完整场景 (OmniGibson 原生, USD + JSON 实例)
  └── systems/                  粒子系统 (流体等), Genesis 不直接用

容器内挂载约定 (genesis-usd:h20, 同 view_usd_scene.py):
  -v /nvme2/matianyi/uni-genesis/behavior-1k:/behavior-1k:ro
  DISPLAY=:99  PYOPENGL_PLATFORM=glx  (noVNC 实时查看, 见 run_viewer.sh)

用法:
  # 列出可用物体类别 / 场景
  python docker-genesis/scenes/view_behavior_scene.py --list

  # 加载单个物体 (最可靠, 对应官方文档 Refrigerator055 例子)
  python docker-genesis/scenes/view_behavior_scene.py --object fridge/<model_id>

  # 加载整场景 (BEHAVIOR scene 是 OmniGibson 原生, 仅几何 + 基础铰接会被解析,
  #            object-state 等 BEHAVIOR 语义不保留)
  python docker-genesis/scenes/view_behavior_scene.py --scene Rs_int

坐标系: BEHAVIOR/OmniGibson 资产为 Z-up, 与 Genesis 一致; gs.morphs.USD 读
USD 元数据自动处理, 不要手动旋转 (参见 [[marble-scene-import]] 的 Y-up 坑作对比)。

注意: 这些 USD 可能引用加密资源, Genesis 不会解密 BEHAVIOR 的加密 mesh。
若加载报缺 mesh, 多半是引用了 .encrypted 资源 —— 先用 OmniGibson 解密导出
一份明文 USD 再喂给 Genesis。本脚本先验证明文 USD 的加载路径。
"""
import argparse
import glob
import os
import sys

ASSET_ROOT = os.environ.get("BEHAVIOR_ROOT", "/behavior-1k")


def _objects_dir():
    return os.path.join(ASSET_ROOT, "objects")


def _scenes_dir():
    return os.path.join(ASSET_ROOT, "scenes")


def list_assets():
    od, sd = _objects_dir(), _scenes_dir()
    print(f"[behavior] asset root: {ASSET_ROOT}")
    if os.path.isdir(od):
        cats = sorted(d for d in os.listdir(od) if os.path.isdir(os.path.join(od, d)))
        print(f"[behavior] {len(cats)} object categories, e.g.: {cats[:20]}")
    else:
        print(f"[behavior] no objects/ dir at {od}")
    if os.path.isdir(sd):
        scenes = sorted(d for d in os.listdir(sd) if os.path.isdir(os.path.join(sd, d)))
        print(f"[behavior] {len(scenes)} scenes: {scenes}")
    else:
        print(f"[behavior] no scenes/ dir at {sd}")


def _resolve_object_usd(spec):
    """spec 形如 '类别/模型' 或 '类别' (取该类别下第一个模型). 返回 .usd 路径。"""
    parts = spec.split("/", 1)
    cat = parts[0]
    cat_dir = os.path.join(_objects_dir(), cat)
    if not os.path.isdir(cat_dir):
        sys.exit(f"[behavior] 类别不存在: {cat_dir}")
    if len(parts) == 2 and parts[1]:
        model_dir = os.path.join(cat_dir, parts[1])
    else:
        models = sorted(d for d in os.listdir(cat_dir) if os.path.isdir(os.path.join(cat_dir, d)))
        if not models:
            sys.exit(f"[behavior] 类别 {cat} 下无模型")
        model_dir = os.path.join(cat_dir, models[0])
        print(f"[behavior] 未指定模型, 取 {models[0]}")
    # 只要明文 .usd, 排除 *.encrypted.usd (Genesis 读不了加密文件)。
    # 若只有 encrypted, 提示先用 decrypt_behavior_usd.py 解密。
    cands = [
        p
        for p in (
            glob.glob(os.path.join(model_dir, "usd", "*.usd"))
            or glob.glob(os.path.join(model_dir, "**", "*.usd"), recursive=True)
        )
        if not p.endswith(".encrypted.usd")
    ]
    if not cands:
        enc = glob.glob(os.path.join(model_dir, "usd", "*.encrypted.usd"))
        if enc:
            sys.exit(
                f"[behavior] {model_dir} 只有加密 USD。先解密:\n"
                f"  python decrypt_behavior_usd.py --object {spec}"
            )
        sys.exit(f"[behavior] {model_dir} 下找不到 .usd")
    return cands[0]


def _resolve_scene_usd(scene_name):
    sd = os.path.join(_scenes_dir(), scene_name)
    if not os.path.isdir(sd):
        sys.exit(f"[behavior] 场景不存在: {sd}")
    # BEHAVIOR 场景通常有 urdf/<name>_best.usd 或 usd/<name>.usd; 兜底递归
    cands = [
        p
        for p in (
            glob.glob(os.path.join(sd, "usd", "*.usd"))
            or glob.glob(os.path.join(sd, "urdf", "*.usd"))
            or glob.glob(os.path.join(sd, "**", "*.usd"), recursive=True)
        )
        if not p.endswith(".encrypted.usd")
    ]
    if not cands:
        sys.exit(f"[behavior] 场景 {scene_name} 下找不到 .usd (可能是纯 JSON 实例, 需 OmniGibson 组装)")
    # 偏好名字里带 best/full 的合并场景文件
    cands.sort(key=lambda p: (("best" not in p.lower()) and ("scene" not in p.lower()), len(p)))
    return cands[0]


def _scene_json(scene_name):
    cands = glob.glob(os.path.join(_scenes_dir(), scene_name, "json", "*_best.json"))
    if not cands:
        sys.exit(f"[behavior] 场景 {scene_name} 无 *_best.json")
    return cands[0]


def _model_usd(category, model):
    """返回 objects/<cat>/<model>/usd/<model>.usd 的明文路径; 缺失返回 None。"""
    usd_dir = os.path.join(_objects_dir(), category, model, "usd")
    cands = [p for p in glob.glob(os.path.join(usd_dir, "*.usd")) if not p.endswith(".encrypted.usd")]
    return cands[0] if cands else None


def parse_scene_instances(scene_name):
    """读 BEHAVIOR 场景 JSON, 返回每个实体的 (name, category, model, scale, pos, quat_wxyz, fixed)。

    - category/model/scale/fixed_base 来自 objects_info.init_info[name].args
    - pos / ori(xyzw) 来自 state.registry.object_registry[name].root_link
      BEHAVIOR 四元数是 xyzw, Genesis morph 要 wxyz, 这里重排。
    """
    import json

    data = json.load(open(_scene_json(scene_name)))
    init = data.get("objects_info", {}).get("init_info", {})
    reg = data.get("state", {}).get("registry", {}).get("object_registry", {})
    out = []
    for name, info in init.items():
        a = info.get("args", {})
        cat, model = a.get("category"), a.get("model")
        if not (cat and model):
            continue
        scale = a.get("scale", [1.0, 1.0, 1.0])
        if isinstance(scale, (int, float)):
            scale = [scale, scale, scale]
        rl = reg.get(name, {}).get("root_link", {})
        pos = rl.get("pos", [0.0, 0.0, 0.0])
        ori = rl.get("ori", [0.0, 0.0, 0.0, 1.0])  # xyzw
        quat_wxyz = (ori[3], ori[0], ori[1], ori[2])
        out.append(
            dict(
                name=name,
                category=cat,
                model=model,
                scale=tuple(scale),
                pos=tuple(pos),
                quat=quat_wxyz,
                fixed=bool(a.get("fixed_base", False)),
            )
        )
    return out


# 结构件类别: 墙/地/天花板/门窗等, 不论 fixed_base 一律固定 (它们是场景骨架)。
_STRUCTURAL = ("walls", "floors", "ceilings", "door", "window", "electric_switch", "countertop")


def assemble_scene(args):
    """BEHAVIOR 场景是纯 JSON 实例表 (无合并 USD): 逐物体解密->明文 USD->按位姿
    add_entity。这是把 OmniGibson 原生场景搬进 Genesis 的正路。
    """
    insts = parse_scene_instances(args.assemble)
    if args.no_ceiling:
        insts = [i for i in insts if not i["category"].startswith("ceilings")]
    if args.limit:
        insts = insts[: args.limit]
    print(f"[behavior] 场景 {args.assemble}: {len(insts)} 个实体待组装", flush=True)

    import genesis as gs

    gs.init(backend=gs.gpu if args.backend == "gpu" else gs.cpu)
    scene = gs.Scene(show_viewer=not args.no_viewer)

    placed = missing = failed = 0
    miss_models = []
    for inst in insts:
        usd = _model_usd(inst["category"], inst["model"])
        if usd is None:
            missing += 1
            miss_models.append(f"{inst['category']}/{inst['model']}")
            continue
        # 结构件 / fixed_base / --all-fixed 都固定; 其余保留可动 (除非 --fixed)。
        is_struct = inst["category"].startswith(_STRUCTURAL)
        fixed = args.all_fixed or args.fixed or is_struct or inst["fixed"]
        try:
            scene.add_entity(
                morph=gs.morphs.USD(
                    file=usd,
                    pos=inst["pos"],
                    quat=inst["quat"],
                    scale=inst["scale"],
                    fixed=fixed,
                ),
            )
            placed += 1
        except Exception as e:  # 某些物体含 Cone 等 Genesis 不支持的参数化几何, 跳过不致命
            failed += 1
            print(f"  [skip] {inst['name']} ({inst['category']}/{inst['model']}): {e}", flush=True)
    print(
        f"[behavior] 放置 {placed}, 缺明文USD {missing}, 解析失败 {failed} / 共 {len(insts)}",
        flush=True,
    )
    if miss_models:
        uniq = sorted(set(miss_models))
        print(f"[behavior] 缺失模型(需先解密): {uniq[:10]}{' ...' if len(uniq) > 10 else ''}", flush=True)
        print(f"           解密: python decrypt_behavior_usd.py --scene {args.assemble}", flush=True)
    if placed == 0:
        sys.exit("[behavior] 没有任何实体被放置, 退出")

    print("[behavior] scene.build() 中 (软件 GL 下大场景较慢, 请耐心)...", flush=True)
    scene.build()
    print(f"[behavior] scene.build() 成功, 已组装 {placed} 个实体", flush=True)

    if args.no_viewer:
        for _ in range(5):
            scene.step()
        print("[behavior] 物理步进 OK, 退出 (--no-viewer)", flush=True)
        return
    while True:
        scene.step()


def main():
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--list", action="store_true", help="列出可用物体类别与场景")
    g.add_argument("--object", help="物体: '类别' 或 '类别/模型'")
    g.add_argument("--scene", help="完整场景名 (走单一合并 USD, 多数 BEHAVIOR 场景无此文件)")
    g.add_argument("--assemble", help="按 JSON 实例组装整场景, 如 Rs_int (BEHAVIOR 推荐路径)")
    ap.add_argument("--backend", default="gpu", choices=["gpu", "cpu"])
    ap.add_argument("--no-viewer", action="store_true", help="只解析加载, 不开 viewer (CI/校验用)")
    ap.add_argument("--fixed", action="store_true", help="把实体固定 (静态场景常用)")
    ap.add_argument("--all-fixed", action="store_true", help="组装时把所有实体都固定 (最稳, 默认推荐)")
    ap.add_argument("--no-ceiling", action="store_true", help="组装时排除 ceilings_* (看内部更清楚)")
    ap.add_argument("--limit", type=int, default=0, help="组装时只放前 N 个实体 (调试用)")
    args = ap.parse_args()

    if args.list:
        list_assets()
        return

    if args.assemble:
        assemble_scene(args)
        return

    usd_path = _resolve_object_usd(args.object) if args.object else _resolve_scene_usd(args.scene)
    print(f"[behavior] 加载 USD: {usd_path}", flush=True)

    import genesis as gs

    gs.init(backend=gs.gpu if args.backend == "gpu" else gs.cpu)
    scene = gs.Scene(show_viewer=not args.no_viewer)

    # add_stage 自动发现 USD 里所有 rigid 实体, 适合整场景; 单物体也可用。
    entities = scene.add_stage(
        morph=gs.morphs.USD(file=usd_path, fixed=args.fixed),
    )
    print(f"[behavior] 解析出 {len(entities)} 个实体", flush=True)
    scene.build()
    print("[behavior] scene.build() 成功", flush=True)

    if args.no_viewer:
        # 校验模式: 跑几步确认物理可推进, 然后退出
        for _ in range(5):
            scene.step()
        print("[behavior] 物理步进 OK, 退出 (--no-viewer)", flush=True)
        return

    while True:
        scene.step()


if __name__ == "__main__":
    main()
