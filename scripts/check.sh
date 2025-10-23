#!/usr/bin/env bash
set -euo pipefail

# Lightweight validation for quick feedback in-between commits.
repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

if ! command -v uv >/dev/null 2>&1; then
  echo "Error: uv not found on PATH. Install uv from https://github.com/astral-sh/uv" >&2
  exit 127
fi

uv run python -m py_compile main.py cch_api.py
