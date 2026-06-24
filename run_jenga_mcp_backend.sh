#!/usr/bin/env bash
# Launch the DEDICATED Genesis physics backend for the Jenga MCP server.
#
# This is a second, independent backend (port 6087, container jenga-ws-mcp),
# kept separate from the browser sandbox's backend (port 6086) so an agent's
# MCP experiments never disturb a human poking the tower in the browser.
#
# It is the same jenga_ws_server.py, just on a different port. The MCP server
# (docker-genesis/jenga_mcp.py) connects to ws://127.0.0.1:6087.
#
# Usage:
#   ./run_jenga_mcp_backend.sh            # foreground, port 6087
#   WS_PORT=6088 ./run_jenga_mcp_backend.sh
#
# Then run the MCP server (host, needs only websockets + mcp):
#   python docker-genesis/jenga_mcp.py
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec env WS_PORT="${WS_PORT:-6087}" NAME="${NAME:-jenga-ws-mcp}" \
    "$REPO/run_jenga_ws.sh"
