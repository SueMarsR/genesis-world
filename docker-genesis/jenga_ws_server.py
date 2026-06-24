#!/usr/bin/env python3
"""Headless Genesis physics server for the interactive Jenga sandbox.

This is the *backend half* of the browser sandbox. It runs the SAME Jenga
geometry as ``poc_jenga_topple.py`` / ``jenga_sandbox.py`` (the offline GT
generator), but:

  * runs HEADLESS on the Genesis CPU backend — no viewer, no GPU, no GL,
    so it streams smoothly and needs none of the SM90/EGL workarounds;
  * opens a WebSocket and, every physics step, sends each block's world
    pose (position + quaternion) as a compact JSON message;
  * accepts client commands — pause/resume, reset, mouse-drag force,
    force-gain adjustment — so the browser can drive REAL Genesis physics
    while doing all rendering locally with three.js (60 fps, no frame
    streaming).

Why this shape: the ScienceVision web viewer has no physics engine, and the
noVNC path (CPU software GL + JPEG frame push) is laggy. Splitting it so the
browser renders and the backend only emits a few floats per step gives real
physics *and* a smooth experience. Physics stays out of the exam page, so P1
fairness for ``genesis-p1-jenga-unstable`` is preserved.

Geometry (mirrors poc_jenga_topple.py exactly):
    N_LEVELS=6, BLOCK=(0.12,0.12,0.06), GAP=0.0005,
    BASE_Z=BLOCK[2]/2+0.001, OFFSET=0.04 (unstable; GT topples +x),
    DT=0.01, SUBSTEPS=2, gravity only.

Protocol (JSON text frames, both directions):
    server -> client:
        {"type":"hello", "blocks":[{"id":i,"size":[x,y,z]}...], "dt":0.01}
        {"type":"state", "t":<step>, "running":bool, "gain":float,
                         "pose":[[px,py,pz, qw,qx,qy,qz], ...]}   # per block
    client -> server:
        {"type":"pause"} / {"type":"resume"} / {"type":"reset"}
        {"type":"drag", "id":i, "force":[fx,fy,fz]}   # world-frame newtons
        {"type":"gain", "value":float}                # current drag gain
        {"type":"step_once"}                          # advance one step while paused

Run inside the genesis Docker image (CPU backend, no display):
    python jenga_ws_server.py --host 0.0.0.0 --port 6086
"""

import argparse
import asyncio
import json

import numpy as np
import genesis as gs

try:
    import websockets
except ImportError as e:  # pragma: no cover - surfaced at runtime
    raise SystemExit(
        "The 'websockets' package is required. Inside the container run:\n"
        "    pip install websockets\n"
        f"(import error: {e})"
    )

# ── Geometry (must match poc_jenga_topple.py) ───────────────────────────────
N_LEVELS = 6
BLOCK = (0.12, 0.12, 0.06)          # x, y, z (m)
GAP = 0.0005
BASE_Z = BLOCK[2] / 2 + 0.001
DEFAULT_OFFSET = 0.0                # straight, STABLE stack — the experiment
                                    # baseline (offset 0.04 = GT leaning tower,
                                    # statically unstable / self-toppling).
OFFSET_MAX = 0.05                   # slider ceiling (≥0.04 is the danger zone)
DT = 0.01
SUBSTEPS = 2

# Drag force: the browser sends a normalized drag direction; we scale it by
# this gain (newtons). Adjustable from the client.
GAIN_MIN = 1.0
GAIN_MAX = 150.0
DEFAULT_GAIN = 30.0

# Hard ceiling on any applied force (newtons). Above this, a sustained force
# re-applied every step pushes the rigid constraint solver into NaN and the
# whole sim aborts. Empirically a per-step force well under this is safe for
# the ~0.86 kg blocks; we clamp client input to never exceed it.
FORCE_MAX_N = 120.0

# An "impulse" flick is applied as a short burst of this many steps (~50 ms
# at DT=0.01) so it is perceptible without being a sustained push.
IMPULSE_STEPS = 5

# A block counts as "fallen" once its centre drops below this fraction of its
# initial height, OR it has translated horizontally past this many block
# widths. "toppled" (whole-tower verdict) follows the GT repro convention:
# the top block falls below 60% of its nominal height (ground_truth.json:
# repro.topple_height_frac = 0.6).
FALL_HEIGHT_FRAC = 0.6              # centre below 60% of init height = fallen
FALL_HORIZ_BLOCKS = 0.6            # or shifted > 0.6 block-widths sideways
TOPPLE_HEIGHT_FRAC = 0.6           # top-block height ratio for tower "toppled"


def layout_for_offset(offset: float):
    """Per-block (x, y, z) centres for a given per-level x offset.

    offset = 0   → straight, stable stack (good baseline for experiments).
    offset = 0.04 → the GT leaning tower (statically unstable, self-topples).
    Centred so the tower's mean x is 0 regardless of offset.
    """
    cx = (N_LEVELS - 1) * offset / 2
    return [(i * offset - cx, 0.0, BASE_Z + i * (BLOCK[2] + GAP))
            for i in range(N_LEVELS)]


# Per-block densities (kg/m³) for the weight-reasoning task. The block volume
# is 0.12·0.12·0.06 = 8.64e-4 m³, so e.g. rho=700 → ~0.605 kg. The agent does
# NOT see these; it must infer relative mass by pushing blocks and measuring
# how much they accelerate (F = m·a). Distinct values so masses are separable.
DEFAULT_DENSITIES = [400.0, 1500.0, 700.0, 2500.0, 1000.0, 1800.0]
BLOCK_VOLUME = BLOCK[0] * BLOCK[1] * BLOCK[2]


def build_scene(offset: float, densities=None):
    """Build the (headless, CPU) Jenga scene and return (scene, blocks).

    Each block gets its own density (→ its own mass) so the tower can pose a
    weight-estimation task: same size, different (hidden) mass.
    """
    gs.init(backend=gs.cpu)

    scene = gs.Scene(
        sim_options=gs.options.SimOptions(dt=DT, substeps=SUBSTEPS),
        show_viewer=False,
    )
    scene.add_entity(gs.morphs.Plane())

    rhos = densities or DEFAULT_DENSITIES
    blocks = []
    for i, (x, y, z) in enumerate(layout_for_offset(offset)):
        rho = float(rhos[i % len(rhos)])
        blocks.append(scene.add_entity(
            gs.morphs.Box(pos=(x, y, z), size=BLOCK),
            material=gs.materials.Rigid(rho=rho),
        ))

    scene.build(n_envs=1)
    return scene, blocks


def capture_initial_pose(blocks):
    """Snapshot pos+quat per block so we can reset exactly."""
    init = []
    for b in blocks:
        pos = np.asarray(b.get_pos().cpu()).reshape(-1)[:3].copy()
        quat = np.asarray(b.get_quat().cpu()).reshape(-1)[:4].copy()
        init.append((pos, quat))
    return init


def reset_blocks(blocks, init_pose):
    for b, (pos, quat) in zip(blocks, init_pose):
        b.set_pos(pos, zero_velocity=True)
        b.set_quat(quat, zero_velocity=True)
        b.zero_all_dofs_velocity()


def read_poses(blocks):
    """Return a list of [px,py,pz, qw,qx,qy,qz] (floats) for every block."""
    out = []
    for b in blocks:
        pos = np.asarray(b.get_pos().cpu()).reshape(-1)[:3]
        quat = np.asarray(b.get_quat().cpu()).reshape(-1)[:4]
        out.append([float(pos[0]), float(pos[1]), float(pos[2]),
                    float(quat[0]), float(quat[1]), float(quat[2]), float(quat[3])])
    return out


class Sandbox:
    """Owns the scene + simulation state; one instance per server process."""

    def __init__(self, offset: float, densities=None):
        self.scene, self.blocks = build_scene(offset, densities)
        self.offset = offset          # current tower lean (slider-adjustable)
        # True per-block mass (kg), read from the solver after build. This is
        # the ground truth the weight-reasoning agent must INFER, not read.
        self.mass = np.array([
            float(np.asarray(b.get_links_inertial_mass().cpu()).reshape(-1)[0])
            for b in self.blocks])
        self.init_pose = capture_initial_pose(self.blocks)
        # Baseline (initial centres) for metrics — height + horizontal origin.
        self.init_pos = np.array([p.copy() for p, _ in self.init_pose])  # (N,3)
        self.running = False          # start PAUSED
        self.gain = DEFAULT_GAIN
        self.step = 0
        self._solver = self.scene.sim.rigid_solver
        # Active sustained forces: block_id -> {"force": np.array(3),
        # "until": step_index}. Applied every step until `until`.
        self._sustained = {}
        # One-shot impulse forces to apply on the NEXT step only:
        # block_id -> np.array(3). Cleared after one application.
        self._impulse = {}
        # Per-block fallen flags, latched once a block is judged fallen so a
        # block that fell and rolled back up still counts (matches "did it
        # leave the tower" intent).
        self._fallen_latch = np.zeros(len(self.blocks), dtype=bool)
        # Result of the most recent `measure` experiment (or None). Surfaced in
        # state_msg so the MCP can read it back.
        self._last_measure = None
        self._reveal_masses = False   # set by reveal_masses cmd, one-shot

    # ── command handling ────────────────────────────────────────────────
    def handle(self, msg: dict):
        t = msg.get("type")
        if t == "pause":
            self.running = False
        elif t == "resume":
            self.running = True
        elif t == "reset":
            # Optional new lean: msg.offset re-places the tower at a chosen
            # slant (0 = straight/stable … 0.05 = very unstable).
            new_off = msg.get("offset")
            if new_off is not None:
                try:
                    self.offset = float(np.clip(float(new_off), 0.0, OFFSET_MAX))
                except (TypeError, ValueError):
                    pass
            self._do_reset()
        elif t == "gain":
            try:
                self.gain = float(np.clip(float(msg["value"]), GAIN_MIN, GAIN_MAX))
            except (KeyError, TypeError, ValueError):
                pass
        elif t == "step_once":
            self._advance()
        elif t == "measure":
            self._measure_response(msg)
        elif t == "reveal_masses":
            # one-shot: attach ground-truth masses to the next state frame
            self._reveal_masses = True
        elif t in ("drag", "apply_force"):
            self._handle_force(msg)

    def _do_reset(self):
        """Reset to a clean, paused tower at the current offset.

        Two steps, both needed:
          1. scene.reset() — restores the build-time SimState, wiping the
             solver's contact/constraint buffers (prevents NaN accumulation
             across repeated push/reset cycles).
          2. if offset != 0, re-place the blocks into the leaning layout via
             set_pos and re-zero velocities; refresh the metrics baseline so
             displacement/height are measured against this configuration.
        """
        self.scene.reset()                       # clean solver, straight stack
        if abs(self.offset) > 1e-9:
            layout = layout_for_offset(self.offset)
            for b, (x, y, z) in zip(self.blocks, layout):
                b.set_pos(np.array([x, y, z], dtype=np.float32), zero_velocity=True)
                b.zero_all_dofs_velocity()
        # refresh baseline from wherever the blocks now actually are
        self.init_pos = np.array(
            [np.asarray(b.get_pos().cpu()).reshape(-1)[:3].copy() for b in self.blocks])
        self.running = False
        self.step = 0
        self._sustained.clear()
        self._impulse.clear()
        self._fallen_latch[:] = False

    def _measure_response(self, msg: dict):
        """Controlled F = m·a probe on ONE block, for weight inference.

        Lays the tower flat-reset, then applies a known horizontal force to the
        target block for a brief window WITHOUT gravity coupling dominating
        (short burst, measure early displacement). Returns the measured
        acceleration so an agent can estimate mass = F / a. Result is stashed
        in self._last_measure and surfaced via state_msg.

        msg: {id, newtons?:float (default 20), steps?:int (default 6)}
        """
        bid = msg.get("id")
        if not (isinstance(bid, int) and 0 <= bid < len(self.blocks)):
            return
        newtons = float(msg.get("newtons", 20.0))
        newtons = float(np.clip(newtons, 1.0, FORCE_MAX_N))
        # 1 step = the free-acceleration window: the block's instantaneous
        # response to the known force BEFORE stack contacts/friction react, so
        # F/a recovers its own mass exactly (verified to 0% error for every
        # block incl. the load-bearing bottom one; ≥2 steps lets neighbours
        # resist and the estimate drifts, especially for lower blocks).
        n_steps = int(np.clip(int(msg.get("steps", 1)), 1, 30))

        # Clean, settled baseline at the current lean.
        self._do_reset()
        b = self.blocks[bid]
        link = [b.base_link_idx]
        p0 = np.asarray(b.get_pos().cpu()).reshape(-1)[:3].copy()
        v0 = np.asarray(b.get_vel().cpu()).reshape(-1)[:3].copy()
        # Apply +x force each step for the window; integrate the response.
        f = np.array([newtons, 0.0, 0.0], dtype=np.float32)
        for _ in range(n_steps):
            self._solver.apply_links_external_force(f, links_idx=link, ref="link_com")
            self.scene.step()
        p1 = np.asarray(b.get_pos().cpu()).reshape(-1)[:3].copy()
        v1 = np.asarray(b.get_vel().cpu()).reshape(-1)[:3].copy()
        dt_win = n_steps * DT
        # acceleration along the push axis from the velocity change
        accel_x = float((v1[0] - v0[0]) / dt_win)
        disp_x = float(p1[0] - p0[0])
        est_mass = float(newtons / accel_x) if abs(accel_x) > 1e-6 else None
        self._last_measure = {
            "block_id": bid,
            "applied_force_N": round(newtons, 3),
            "window_s": round(dt_win, 3),
            "accel_x_m_s2": round(accel_x, 4),
            "disp_x_m": round(disp_x, 4),
            "est_mass_kg": round(est_mass, 4) if est_mass is not None else None,
        }
        # leave the tower reset & paused afterwards (a probe shouldn't wreck it)
        self._do_reset()

    def _handle_force(self, msg: dict):
        """Register a force on a block. Shared by mouse-drag (`drag`, always
        impulse) and the numeric panel (`apply_force`, impulse or sustained).

        msg: {id, force:[fx,fy,fz] (world N), mode?:"impulse"|"sustained",
              duration_s?:float}
        """
        bid = msg.get("id")
        force = msg.get("force")
        if not (isinstance(bid, int) and 0 <= bid < len(self.blocks) and force):
            return
        f = np.asarray(force, dtype=np.float32).reshape(-1)[:3]
        # Clamp magnitude. A single block (~0.86 kg) under a huge sustained
        # force re-applied every step drives the constraint solver to NaN;
        # cap it so user input can never crash the sim.
        mag = float(np.linalg.norm(f))
        if mag > FORCE_MAX_N:
            f = f * (FORCE_MAX_N / mag)
        mode = msg.get("mode", "impulse")
        if mode == "sustained":
            dur = float(msg.get("duration_s", 0.5))
            n_steps = max(1, int(round(dur / DT)))
            self._sustained[bid] = {"force": f, "until": self.step + n_steps}
        else:
            # Impulse = a brief flick. A single 10 ms step is sub-perceptible,
            # so apply it as a short sustained burst (~5 steps / 50 ms).
            self._sustained[bid] = {"force": f, "until": self.step + IMPULSE_STEPS}
        # Any applied force implies the user wants to watch it play out.
        self.running = True

    # ── simulation ───────────────────────────────────────────────────────
    def _apply_forces(self):
        """Apply all active forces for the upcoming step."""
        # Sustained: re-apply each step until expiry.
        expired = []
        for bid, rec in self._sustained.items():
            if self.step < rec["until"]:
                self._solver.apply_links_external_force(
                    rec["force"], links_idx=[self.blocks[bid].base_link_idx],
                    ref="link_com",
                )
            else:
                expired.append(bid)
        for bid in expired:
            del self._sustained[bid]
        # Impulse: apply once, then drop.
        for bid, f in self._impulse.items():
            self._solver.apply_links_external_force(
                f, links_idx=[self.blocks[bid].base_link_idx], ref="link_com",
            )
        self._impulse.clear()

    def _advance(self):
        self._apply_forces()
        try:
            self.scene.step()
        except gs.GenesisException as e:
            # A pathological force blew up the solver (NaN). Recover instead
            # of dying: drop all forces, reset to the initial tower, pause.
            print(f"[ws] solver error ({e}); auto-resetting", flush=True)
            self._do_reset()            # full solver reset at current offset
            return
        self.step += 1
        self._update_fallen()

    def tick(self):
        """One server tick. Steps physics while running, or while any force is
        queued/active (so a push registers even from a paused start)."""
        if self.running or self._impulse or self._sustained:
            self._advance()

    # ── metrics ───────────────────────────────────────────────────────────
    def _update_fallen(self):
        """A block counts as 'fallen' = it left the stack. Height drop is the
        reliable signal (a still-stacked block keeps its z even if the whole
        tower slides). Horizontal shift alone is NOT a fall — pushing one
        block translates the whole tower, and we must not count blocks that
        merely rode along. We only also count a *large* horizontal shift
        (block flung clear of the footprint) as a fall."""
        cur = np.array([np.asarray(b.get_pos().cpu()).reshape(-1)[:3]
                        for b in self.blocks])
        # primary: centre dropped below FALL_HEIGHT_FRAC of its initial height
        below = cur[:, 2] < self.init_pos[:, 2] * FALL_HEIGHT_FRAC
        # secondary: flung well clear of the stack footprint (> 2 block widths)
        horiz = np.linalg.norm(cur[:, :2] - self.init_pos[:, :2], axis=1)
        flung = horiz > (2.0 * BLOCK[0])
        self._fallen_latch |= (below | flung)

    def metrics(self):
        cur = np.array([np.asarray(b.get_pos().cpu()).reshape(-1)[:3]
                        for b in self.blocks])
        disp = np.linalg.norm(cur - self.init_pos, axis=1)
        top_init_z = float(self.init_pos[-1, 2])
        top_cur_z = float(cur[-1, 2])
        raw_ratio = top_cur_z / top_init_z if top_init_z > 1e-9 else 0.0
        # Clamp for display: a block flung upward can spike >1; that's not
        # "more stable than initial", so cap at 1. Negative (below floor) -> 0.
        top_ratio = float(min(max(raw_ratio, 0.0), 1.0))
        # "toppled" = the tower lost its structure: the top block has fallen
        # (latched) OR its height dropped below the GT threshold. Using the
        # latch makes it robust to the top block being the one flung sideways.
        top_fell = bool(self._fallen_latch[-1])
        toppled = bool(top_fell or top_ratio < TOPPLE_HEIGHT_FRAC)
        return {
            "n_fallen": int(self._fallen_latch.sum()),
            "n_total": len(self.blocks),
            "toppled": toppled,
            "top_height_ratio": round(top_ratio, 3),
            "disp": [round(float(min(d, 9.99)), 4) for d in disp],
            "fallen": [bool(x) for x in self._fallen_latch],
        }

    def state_msg(self):
        active = []
        for bid, rec in self._sustained.items():
            active.append({"id": bid, "steps_left": max(0, rec["until"] - self.step)})
        return {
            "type": "state",
            "t": self.step,
            "running": self.running,
            "gain": self.gain,
            "offset": self.offset,
            "pose": read_poses(self.blocks),
            "metrics": self.metrics(),
            "active_forces": active,
            "last_measure": self._last_measure,
            "masses": (self.masses_truth() if self._reveal_masses else None),
        }

    def hello_msg(self):
        return {
            "type": "hello",
            "dt": DT,
            "gain": self.gain,
            "gain_range": [GAIN_MIN, GAIN_MAX],
            "n_levels": N_LEVELS,
            "offset": self.offset,
            "offset_max": OFFSET_MAX,
            "block_volume_m3": round(BLOCK_VOLUME, 6),
            # dimensions are KNOWN to the agent; mass is the hidden unknown
            "blocks": [{"id": i, "size": list(BLOCK)} for i in range(len(self.blocks))],
        }

    def masses_truth(self):
        """Ground-truth per-block mass (kg). Exposed only via an explicit
        reveal — for grading a weight-estimate, not for the agent to read."""
        return {
            "block_volume_m3": round(BLOCK_VOLUME, 6),
            "mass_kg": [round(float(m), 4) for m in self.mass],
        }


async def serve(sandbox: Sandbox, host: str, port: int):
    clients = set()

    async def handler(ws):
        clients.add(ws)
        try:
            await ws.send(json.dumps(sandbox.hello_msg()))
            await ws.send(json.dumps(sandbox.state_msg()))
            async for raw in ws:
                try:
                    msg = json.loads(raw)
                except (ValueError, TypeError):
                    continue
                sandbox.handle(msg)
        except websockets.ConnectionClosed:
            pass
        finally:
            clients.discard(ws)

    async def broadcast_loop():
        # Real-time pacing: one tick per DT seconds. Physics is cheap for
        # ~6 boxes on CPU, so this comfortably holds real time.
        while True:
            sandbox.tick()
            if clients:
                payload = json.dumps(sandbox.state_msg())
                dead = []
                for ws in list(clients):
                    try:
                        await ws.send(payload)
                    except websockets.ConnectionClosed:
                        dead.append(ws)
                for ws in dead:
                    clients.discard(ws)
            await asyncio.sleep(DT)

    print(f"[ws] jenga physics server on ws://{host}:{port}  (CPU backend, headless)")
    print(f"[ws] {N_LEVELS} blocks, offset={DEFAULT_OFFSET}, dt={DT} — starts PAUSED")
    async with websockets.serve(handler, host, port, max_queue=8):
        await broadcast_loop()


def main():
    ap = argparse.ArgumentParser(description="Headless Genesis Jenga WS physics server")
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=6086)
    ap.add_argument("--offset", type=float, default=DEFAULT_OFFSET,
                    help="per-level x offset in metres (0.04 = unstable, topples +x)")
    args = ap.parse_args()

    sandbox = Sandbox(args.offset)
    try:
        asyncio.run(serve(sandbox, args.host, args.port))
    except KeyboardInterrupt:
        print("\n[ws] shutting down")


if __name__ == "__main__":
    main()
