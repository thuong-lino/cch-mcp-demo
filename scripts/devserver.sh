#!/usr/bin/env bash
set -euo pipefail

# Ensure deps are installed then start the MCP server.
repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

if ! command -v uv >/dev/null 2>&1; then
  echo "Error: uv not found on PATH. Install uv from https://github.com/astral-sh/uv" >&2
  exit 127
fi

uv sync --frozen || uv sync

if uv run mcp --help 2>/dev/null | grep -q "devserver"; then
  uv run mcp devserver main:mcp --transport stdio "$@"
else
  uv run mcp run main:mcp --transport stdio "$@"
fi
