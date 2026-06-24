#!/usr/bin/env python3
"""MCP server exposing the Jenga physics sandbox as callable tools.

A thin adapter (it does NOT run physics itself): it connects to an
already-running headless Genesis WS backend (jenga_ws_server.py, default
ws://127.0.0.1:6087 — a port DEDICATED to the agent, kept separate from the
browser's 6086) and forwards structured tool calls as WS commands, reading the
streamed state back. So an LLM/agent can "do physics experiments on the tower"
through tools, while a human drives an identical backend in the browser.

Modeled on book_cloth_mcp.py.

Two tool families:

  General physics interaction
    describe_scene()                  -> static layout (blocks, sizes, lean)
    get_scene_state()                 -> live snapshot: poses + result metrics
    apply_force(block, newtons,
                heading_deg, up_n,
                mode, duration_s)      -> push a block; returns metrics
    set_tower_lean(offset)            -> re-lean the tower (0=stable .. unstable)
    reset() / pause() / resume()

  Weight reasoning (the "how heavy is each block?" task)
    get_block_dimensions()            -> per-block size + volume (mass HIDDEN)
    measure_response(block, newtons)  -> apply a known force, return the
                                         block's acceleration & a F/a mass
                                         estimate (the inference primitive)
    reveal_masses()                   -> ground-truth masses (for GRADING only;
                                         an agent solving the task must infer)

Run (host; needs only websockets + mcp, no GPU/genesis):
    python docker-genesis/jenga_mcp.py            # stdio MCP server
Override backend:  JENGA_WS_URL=ws://host:6087
"""
import asyncio
import json
import math
import os

import websockets
from mcp.server.fastmcp import FastMCP

WS_URL = os.environ.get("JENGA_WS_URL", "ws://127.0.0.1:6087")

mcp = FastMCP("genesis-jenga")


async def _rpc(command: dict | None, drain: int = 6) -> dict:
    """Open a short-lived WS connection, optionally send one command, then read
    `drain` state frames and return the last one merged with the hello info.

    The backend streams `state` continuously; draining a few frames lets a
    just-sent command (a push, a measure) settle before we snapshot.
    """
    async with websockets.connect(WS_URL, open_timeout=8, max_queue=16) as ws:
        hello = json.loads(await ws.recv())
        state = json.loads(await ws.recv())
        if command is not None:
            await ws.send(json.dumps(command))
        for _ in range(drain):
            try:
                state = json.loads(await asyncio.wait_for(ws.recv(), timeout=3))
            except asyncio.TimeoutError:
                break
        return {"hello": hello, "state": state}


def _run(command: dict | None = None, drain: int = 6) -> dict:
    return asyncio.run(_rpc(command, drain))


def _block_levels(n):
    return {i: ("top" if i == n - 1 else "bottom" if i == 0 else f"level {i+1}")
            for i in range(n)}


# ── general physics interaction ─────────────────────────────────────────────
@mcp.tool()
def describe_scene() -> dict:
    """Static description of the Jenga sandbox: number of blocks, their size,
    the current tower lean, and the force/lean ranges. Block dimensions are
    known; per-block mass is NOT given here (see the weight-reasoning tools)."""
    h = _run(None, drain=0)["hello"]
    n = len(h["blocks"])
    levels = _block_levels(n)
    return {
        "task": "A stack of same-size blocks forms a tower. You can push any "
                "block with a chosen force/direction and watch the physics, or "
                "probe a block to infer its (hidden) mass.",
        "n_blocks": n,
        "block_size_m": h["blocks"][0]["size"] if n else None,
        "block_volume_m3": h.get("block_volume_m3"),
        "tower_lean_offset": h.get("offset"),
        "lean_max": h.get("offset_max"),
        "force_range_N": h.get("gain_range"),
        "blocks": [{"block_id": b["id"], "level": levels[b["id"]],
                    "size_m": b["size"]} for b in h["blocks"]],
        "heading_convention": "heading_deg: 0=+x, 90=+y, 180=-x, -90=-y "
                              "(horizontal plane); up_n is the vertical (z) force.",
    }


def _state_view(s):
    m = s.get("metrics", {})
    return {
        "running": s.get("running"),
        "tower_lean_offset": s.get("offset"),
        "toppled": m.get("toppled"),
        "blocks_fallen": m.get("n_fallen"),
        "n_total": m.get("n_total"),
        "top_height_ratio": m.get("top_height_ratio"),
        "per_block_displacement_m": m.get("disp"),
        "per_block_fallen": m.get("fallen"),
    }


@mcp.tool()
def get_scene_state() -> dict:
    """Live snapshot for reasoning: whether the tower has toppled, how many
    blocks have fallen, the top-block height ratio, and each block's
    displacement from its start position."""
    return _state_view(_run(None, drain=2)["state"])


@mcp.tool()
def apply_force(block_id: int, newtons: float, heading_deg: float = 0.0,
                up_n: float = 0.0, mode: str = "impulse",
                duration_s: float = 0.5) -> dict:
    """Push block `block_id` with a force of `newtons` along `heading_deg`
    (0=+x, 90=+y) plus an optional vertical `up_n` (z). `mode` is "impulse"
    (a brief flick) or "sustained" (held for `duration_s`). Returns the
    resulting scene state so you can see what fell."""
    rad = math.radians(heading_deg)
    fx = newtons * math.cos(rad)
    fy = newtons * math.sin(rad)
    cmd = {"type": "apply_force", "id": int(block_id),
           "force": [fx, fy, float(up_n)], "mode": mode}
    if mode == "sustained":
        cmd["duration_s"] = float(duration_s)
    return _state_view(_run(cmd, drain=140)["state"])


@mcp.tool()
def set_tower_lean(offset: float) -> dict:
    """Re-build the tower at a chosen lean: 0 = straight & stable, ~0.04 = the
    unstable leaning tower that self-topples. Resets and pauses."""
    return _state_view(_run({"type": "reset", "offset": float(offset)}, drain=4)["state"])


@mcp.tool()
def reset() -> dict:
    """Reset the tower to its clean, paused starting state (current lean)."""
    return _state_view(_run({"type": "reset"}, drain=4)["state"])


@mcp.tool()
def pause() -> dict:
    """Pause the physics simulation."""
    _run({"type": "pause"}, drain=1)
    return {"running": False}


@mcp.tool()
def resume() -> dict:
    """Resume the physics simulation (let queued/contact forces play out)."""
    _run({"type": "resume"}, drain=1)
    return {"running": True}


# ── weight reasoning ────────────────────────────────────────────────────────
@mcp.tool()
def get_block_dimensions() -> dict:
    """Per-block dimensions and volume — what you KNOW. The mass is hidden; you
    must infer it (see measure_response). All blocks share the same size, so
    equal volume; different blocks may have different (hidden) densities."""
    h = _run(None, drain=0)["hello"]
    levels = _block_levels(len(h["blocks"]))
    return {
        "block_volume_m3": h.get("block_volume_m3"),
        "blocks": [{"block_id": b["id"], "level": levels[b["id"]],
                    "size_m": b["size"]} for b in h["blocks"]],
        "hint": "mass = density × volume. Probe a block with measure_response "
                "to get its acceleration under a known force, then mass = F / a.",
    }


@mcp.tool()
def measure_response(block_id: int, newtons: float = 20.0) -> dict:
    """Inference primitive for weight estimation. Applies a KNOWN horizontal
    force of `newtons` to block `block_id` from a clean reset, measures the
    block's resulting acceleration, and returns it along with a F/a mass
    estimate. The tower is reset afterward. Lighter blocks accelerate more."""
    r = _run({"type": "measure", "id": int(block_id), "newtons": float(newtons)},
             drain=10)
    # drain until the measure result for this block appears
    lm = r["state"].get("last_measure")
    if not lm or lm.get("block_id") != int(block_id):
        # one more short read in case the result frame came late
        r = _run(None, drain=4)
        lm = r["state"].get("last_measure")
    if not lm:
        return {"error": "no measurement returned; backend may be busy"}
    return {
        "block_id": lm["block_id"],
        "applied_force_N": lm["applied_force_N"],
        "measured_acceleration_m_s2": lm["accel_x_m_s2"],
        "displacement_m": lm["disp_x_m"],
        "estimated_mass_kg": lm["est_mass_kg"],
        "note": "estimated_mass_kg = applied_force_N / measured_acceleration. "
                "Repeat with different forces to average out contact noise.",
    }


@mcp.tool()
def reveal_masses() -> dict:
    """GROUND-TRUTH per-block masses (kg). For GRADING a weight estimate only —
    an agent solving the task should infer masses via measure_response, not
    call this."""
    r = _run({"type": "reveal_masses"}, drain=3)
    masses = r["state"].get("masses")
    if not masses:
        return {"error": "masses not revealed; backend may not support it"}
    return {
        "block_volume_m3": masses.get("block_volume_m3"),
        "mass_kg": masses.get("mass_kg"),
    }


if __name__ == "__main__":
    mcp.run()
