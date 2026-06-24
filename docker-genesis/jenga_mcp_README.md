# Jenga physics MCP tool

Exposes the interactive Jenga sandbox as MCP tools so an LLM/agent can **do
physics experiments on the tower** — push blocks, watch what topples, and infer
hidden per-block masses — through structured tool calls. Modeled on
`book_cloth_mcp.py`.

It is a thin adapter: physics runs in a headless Genesis backend
(`jenga_ws_server.py`); the MCP server (`jenga_mcp.py`) forwards tool calls to
it over a WebSocket. The agent uses a **dedicated backend on port 6087**, kept
separate from the browser sandbox's backend (6086) so agent experiments and a
human poking the tower in the browser never interfere.

```
 MCP client (LLM)  --stdio-->  jenga_mcp.py  --ws://127.0.0.1:6087-->  jenga_ws_server.py (Genesis CPU physics)
```

## Run

1. Start the dedicated physics backend (Docker, CPU, no GPU):
   ```bash
   ./run_jenga_mcp_backend.sh          # container jenga-ws-mcp on :6087
   ```
2. Register the MCP server with your client. It runs over stdio and needs only
   `websockets` + `mcp` (no GPU/genesis):
   ```json
   {
     "mcpServers": {
       "genesis-jenga": {
         "command": "python",
         "args": ["/home/matianyi/Uni-Genesis/docker-genesis/jenga_mcp.py"],
         "env": { "JENGA_WS_URL": "ws://127.0.0.1:6087" }
       }
     }
   }
   ```

## Tools

**General physics interaction**
- `describe_scene()` — static layout: block count, size, current lean, ranges.
- `get_scene_state()` — live: toppled?, blocks fallen, top-height ratio, per-block displacement.
- `apply_force(block_id, newtons, heading_deg=0, up_n=0, mode="impulse", duration_s=0.5)` — push a block (heading 0=+x, 90=+y); returns resulting state.
- `set_tower_lean(offset)` — re-build at a chosen lean (0 = stable straight, ~0.04 = self-toppling).
- `reset()`, `pause()`, `resume()`.

**Weight reasoning** ("how heavy is each block?")
- `get_block_dimensions()` — per-block size + volume. **Mass is hidden.**
- `measure_response(block_id, newtons=20)` — the inference primitive: applies a
  known force from a clean reset and returns the block's **acceleration** and a
  `F/a` mass estimate. Lighter blocks accelerate more. (Internally a 1-step
  free-acceleration probe → recovers the block's own mass to ~0% error,
  including the load-bearing bottom block.)
- `reveal_masses()` — ground-truth masses, **for grading only**; an agent
  solving the task should infer via `measure_response`, not call this.

## The weight-reasoning task

All blocks share the same dimensions (so equal volume) but have different
hidden densities → different masses. The agent is told the size, and must
estimate each block's mass. The intended solution: `mass = F / a` from
`measure_response`. `reveal_masses()` lets a grader check the estimate.

This exercises whether interactive 3D physics helps reasoning: the size alone
is insufficient (you can't see density); the agent must *act* (push) and
*observe* (acceleration) to recover mass.
