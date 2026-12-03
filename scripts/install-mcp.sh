#!/bin/bash
# Registers the MCP server in Claude Code (user scope).
# Any BB_* variable set in your shell (e.g. BB_BASE_URL, BB_ENABLE_SUBMIT) is passed along.
set -euo pipefail
BIN="${BB_STATE_DIR:-$HOME/.blackboard-mcp}/venv/bin/bb-mcp"

ENV_ARGS=()
while IFS='=' read -r name value; do
  ENV_ARGS+=(-e "$name=$value")
done < <(env | grep '^BB_' || true)

claude mcp remove blackboard -s user 2>/dev/null || true
claude mcp add blackboard -s user ${ENV_ARGS[@]+"${ENV_ARGS[@]}"} -- "$BIN"
echo "MCP server 'blackboard' added. Restart Claude Code to use it."
