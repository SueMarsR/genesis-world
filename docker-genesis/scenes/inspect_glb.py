#!/usr/bin/env python
"""探查 GLB 结构 (mesh/面数/bbox/材质), 不依赖 trimesh —— 直接解析 glTF JSON chunk。

用法:
    python3 docker-genesis/scenes/inspect_glb.py <path/to/file.glb>

用于新场景入库时填 meta.json / MANIFEST.md 的几何字段。
"""
import json
import struct
import sys


def inspect(path):
    with open(path, "rb") as f:
        magic, ver, length = struct.unpack("<III", f.read(12))
        clen, ctype = struct.unpack("<II", f.read(8))
        j = json.loads(f.read(clen))

    acc = j.get("accessors", [])
    meshes = j.get("meshes", [])
    prims = [(m, p) for m in meshes for p in m.get("primitives", [])]

    nv = sum(acc[p["attributes"]["POSITION"]]["count"]
             for _, p in prims if "POSITION" in p["attributes"])
    ni = sum(acc[p["indices"]]["count"] for _, p in prims if "indices" in p)

    mins, maxs = [], []
    for _, p in prims:
        a = acc[p["attributes"]["POSITION"]]
        if "min" in a and "max" in a:
            mins.append(a["min"]); maxs.append(a["max"])

    print(f"file            : {path}")
    print(f"glTF version    : {ver}   bytes: {length}")
    print(f"meshes          : {len(meshes)}")
    print(f"primitives      : {len(prims)}")
    print(f"materials       : {len(j.get('materials', []))}")
    print(f"vertices        : {nv}")
    print(f"triangles       : {ni // 3}")
    if mins:
        mn = [round(min(x[i] for x in mins), 3) for i in range(3)]
        mx = [round(max(x[i] for x in maxs), 3) for i in range(3)]
        ext = [round(mx[i] - mn[i], 3) for i in range(3)]
        print(f"bbox min (raw)  : {mn}")
        print(f"bbox max (raw)  : {mx}")
        print(f"extents x,y,z   : {ext}")
        up = "Y" if ext[1] == min(ext) else ("Z" if ext[2] == min(ext) else "?")
        print(f"likely up-axis  : {up}  (smallest extent dim; GLB standard is Y-up)")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("用法: python3 inspect_glb.py <file.glb>", file=sys.stderr)
        sys.exit(1)
    inspect(sys.argv[1])
