#!/usr/bin/env python3
"""Interactive jenga-tower physics sandbox (real Genesis physics, noVNC viewer).

Same leaning-tower geometry as `poc_jenga_topple.py` (6 blocks, each shifted
+x by OFFSET), but here it is an *interactive* scene instead of an offline
prediction: you drag blocks with the mouse and watch them obey real Genesis
rigid-body dynamics. This is an exploration/teaching tool, NOT the P1 grading
path — the answer to the jenga task must still come from the deterministic
offline rollout, and that task forbids running a simulator. Keep this separate
from the tasks page (see the genesis-novnc-viewer / sciencevision-viewer memos).

The mouse drag-to-apply-force is Genesis's stock `MouseInteractionPlugin`
(`use_force=True`): a spring pulls the grabbed block toward the cursor on a
drag plane, so the DIRECTION is wherever you drag and the MAGNITUDE grows with
both the drag distance and the spring stiffness. We add three things on top:

  * force magnitude control  — [ / ] (or N / M) scale spring_const down / up
  * one-key reset            — X restores every block to its recorded initial
                               pose with velocities zeroed, and re-pauses
  * pause / resume           — SPACE; the tower is UNSTABLE at OFFSET=0.04, so
                               it starts PAUSED, letting you frame the view and
                               pick a force before releasing physics.

Run via the noVNC viewer container (see genesis-novnc-viewer memo):
    GPU=3 ./run_viewer.sh python docker-genesis/jenga_sandbox.py
    # then open http://10.0.0.132:6080/vnc.html and Connect
Controls are also printed to the container log on startup.
"""
from __future__ import annotations

import argparse

import numpy as np

import genesis as gs
import genesis.vis.keybindings as kb

# ── tower geometry (mirrors poc_jenga_topple.py so the sandbox matches the task) ──
N_LEVELS = 6
BLOCK = (0.12, 0.12, 0.06)  # x, y, z (m)
GAP = 0.0005
BASE_Z = BLOCK[2] / 2 + 0.001
DEFAULT_OFFSET = 0.04       # GT for this offset is "topples +x" → tower is unstable

DT = 0.01
SUBSTEPS = 2

# Spring stiffness = drag-force "gain". These bracket the adjustable range.
SPRING_MIN = 50.0
SPRING_MAX = 20000.0
SPRING_STEP = 1.5           # multiplicative step per keypress

PALETTE = [
    (0.86, 0.31, 0.31), (0.31, 0.63, 0.86), (0.47, 0.78, 0.47),
    (0.90, 0.75, 0.35), (0.71, 0.47, 0.82), (0.35, 0.78, 0.78),
]


def build_scene(offset: float):
    gs.init(backend=gs.gpu)

    cx = (N_LEVELS - 1) * offset / 2
    scene = gs.Scene(
        sim_options=gs.options.SimOptions(dt=DT, substeps=SUBSTEPS),
        viewer_options=gs.options.ViewerOptions(
            camera_pos=(cx + 1.1, -1.1, 0.55),
            camera_lookat=(cx, 0.0, 0.18),
            camera_fov=45,
        ),
        profiling_options=gs.options.ProfilingOptions(show_FPS=False),
        show_viewer=True,
    )
    scene.add_entity(gs.morphs.Plane())

    blocks = []
    for i in range(N_LEVELS):
        z = BASE_Z + i * (BLOCK[2] + GAP)
        x = i * offset
        b = scene.add_entity(
            gs.morphs.Box(pos=(x, 0.0, z), size=BLOCK),
            surface=gs.surfaces.Default(color=PALETTE[i % len(PALETTE)]),
        )
        blocks.append(b)

    plugin = gs.vis.viewer_plugins.MouseInteractionPlugin(
        use_force=True,
        spring_const=1000.0,
        color=(0.1, 0.6, 0.8, 0.6),
    )
    scene.viewer.add_plugin(plugin)

    scene.build(n_envs=1)
    return scene, blocks, plugin


def record_initial_pose(blocks):
    """Snapshot pose right after build → the state R resets to."""
    init = []
    for b in blocks:
        pos = np.asarray(b.get_pos().cpu()).reshape(-1)[:3].copy()
        quat = np.asarray(b.get_quat().cpu()).reshape(-1)[:4].copy()  # w,x,y,z
        init.append((pos, quat))
    return init


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--offset", type=float, default=DEFAULT_OFFSET,
                    help="per-level +x offset in metres (tower lean)")
    args = ap.parse_args()

    scene, blocks, plugin = build_scene(args.offset)
    init_pose = record_initial_pose(blocks)

    # ── interactive state shared with keybind callbacks ──
    state = {"running": False, "alive": True}

    def toggle_pause():
        state["running"] = not state["running"]
        gs.logger.info(f"[sandbox] {'RESUMED — physics live' if state['running'] else 'PAUSED'}")

    def reset_scene():
        for b, (pos, quat) in zip(blocks, init_pose):
            b.set_pos(pos, zero_velocity=True)
            b.set_quat(quat, zero_velocity=True)
            b.zero_all_dofs_velocity()
        state["running"] = False
        gs.logger.info("[sandbox] RESET to initial tower — paused. SPACE to release physics.")

    def scale_force(factor):
        new = float(np.clip(plugin.spring_const * factor, SPRING_MIN, SPRING_MAX))
        plugin.spring_const = new
        gs.logger.info(f"[sandbox] drag force gain (spring_const) = {new:.0f}")

    def quit_sandbox():
        state["alive"] = False

    # NOTE: the viewer's DefaultControlsPlugin already claims many letter keys
    # (R=record, S=save, Z/A/H/F/V/W/L/D/O/C/P=toggles). Picking a free key and
    # registering with overwrite=False makes a clash a hard error (we hit R=record
    # once). We deliberately use keys NOT in that set: X (reset), N/M and [ ] (force).
    scene.viewer.register_keybinds(
        kb.Keybind("sandbox_pause", kb.Key.SPACE, kb.KeyAction.RELEASE, callback=toggle_pause),
        kb.Keybind("sandbox_reset", kb.Key.X, kb.KeyAction.RELEASE, callback=reset_scene),
        kb.Keybind("sandbox_force_down", kb.Key.BRACKETLEFT, kb.KeyAction.RELEASE,
                   callback=scale_force, args=(1.0 / SPRING_STEP,)),
        kb.Keybind("sandbox_force_up", kb.Key.BRACKETRIGHT, kb.KeyAction.RELEASE,
                   callback=scale_force, args=(SPRING_STEP,)),
        # letter aliases for force (brackets can be awkward over VNC keyboards)
        kb.Keybind("sandbox_force_down_n", kb.Key.N, kb.KeyAction.RELEASE,
                   callback=scale_force, args=(1.0 / SPRING_STEP,)),
        kb.Keybind("sandbox_force_up_m", kb.Key.M, kb.KeyAction.RELEASE,
                   callback=scale_force, args=(SPRING_STEP,)),
        kb.Keybind("sandbox_quit", kb.Key.ESCAPE, kb.KeyAction.RELEASE, callback=quit_sandbox),
    )

    gs.logger.info(
        "\n[sandbox] jenga interactive physics — controls:\n"
        "  LEFT-DRAG a block : apply spring force (direction = drag, magnitude grows with distance × gain)\n"
        "  SCROLL while held : rotate the drag plane (push in depth)\n"
        "  SPACE             : pause / resume physics (starts PAUSED)\n"
        "  X                 : reset tower to initial state (and pause)\n"
        "  [ / ]  or  N / M  : decrease / increase drag force gain\n"
        "  ESC               : quit\n"
        f"  initial drag force gain = {plugin.spring_const:.0f} "
        f"(range {SPRING_MIN:.0f}–{SPRING_MAX:.0f})"
    )

    try:
        while state["alive"]:
            if state["running"]:
                scene.step()
            else:
                # keep the viewer responsive (handle input, redraw) while paused
                scene.viewer.update()
    except KeyboardInterrupt:
        gs.logger.info("[sandbox] interrupted.")
    finally:
        gs.logger.info("[sandbox] finished.")


if __name__ == "__main__":
    main()
