#!/bin/bash
# Installs the Python environment in ~/.blackboard-mcp/venv, then opens a window to sign in.
set -euo pipefail
cd "$(dirname "$0")/.."

if ! command -v uv >/dev/null; then
  echo "uv is required: https://docs.astral.sh/uv/getting-started/installation/" >&2
  exit 1
fi

export UV_PROJECT_ENVIRONMENT="${BB_STATE_DIR:-$HOME/.blackboard-mcp}/venv"
uv sync
"$UV_PROJECT_ENVIRONMENT/bin/playwright" install chromium
"$UV_PROJECT_ENVIRONMENT/bin/bb-login"
