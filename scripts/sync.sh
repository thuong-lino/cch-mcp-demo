#!/usr/bin/env bash
set -euo pipefail

# Sync the local uv environment so the MCP server has its dependencies.
repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

if ! command -v uv >/dev/null 2>&1; then
  echo "Error: uv not found on PATH. Install uv from https://github.com/astral-sh/uv" >&2
  exit 127
fi

uv sync "$@"
