# Repository Guidelines

## Project Structure & Module Organization
This repository hosts a minimal FastMCP server demo. Application logic lives in `main.py`, which registers the `FastMCP` instance alongside its tools, resources, and prompts. Project metadata and dependencies are managed in `pyproject.toml`, with the resolved versions pinned in `uv.lock`. Runtime artifacts such as `__pycache__/` should stay untracked; place new modules under the project root (for example, `tools/` or `resources/`) as functionality grows. Add a peer `tests/` package to keep automated checks aligned with the code layout.

## Build, Test, and Development Commands
Install the locked dependencies with `uv sync` (or activate the provided `.venv/` if you inherit it). Helper scripts in `scripts/` wrap the common flows:

```bash
./scripts/sync.sh                # install dependencies
./scripts/devserver.sh           # start the MCP server
./scripts/check.sh               # run py_compile sanity check
```

Windows users can call the `.ps1` equivalents. Under the hood the dev server script runs:

```bash
mcp devserver main:mcp --transport stdio        # prefix with `uv run` when using uv
```

The command loads the exported `mcp` object from `main.py` and exposes it to compatible clients over stdio.

## Coding Style & Naming Conventions
Follow standard PEP 8 rules with four-space indentation and type hints on public callables. Continue the current decorator pattern—tools named with verbs (`add_numbers`) beneath `@mcp.tool()`, resources with descriptive nouns (`greeting`) beneath `@mcp.resource(...)`, and prompts using `@mcp.prompt()`. Keep docstrings focused on intent, rely on f-strings for string formatting, and refactor into modules when a file approaches 200 lines to preserve readability.

## Testing Guidelines
Adopt `pytest` for new coverage; add it with `uv add --dev pytest` when introducing the first suite. Mirror the source layout under `tests/` (e.g., `tests/test_add.py`) and name test functions descriptively such as `test_add_handles_negative_inputs`. Run the suite with `uv run pytest` and target both happy-path and input-validation branches for each tool, resource, and prompt.

## Commit & Pull Request Guidelines
Write commit subjects in imperative mood capped near 72 characters (e.g., `Add subtraction resource`). Bundle related changes and leave formatting-only tweaks out of functional commits. Pull requests should summarize the behavioral impact, link any tracking issues, and include CLI transcripts or screenshots that demonstrate the MCP interaction. Call out protocol changes or new transports explicitly and request a peer review before merging.

## Security & Configuration Tips
Keep CCH credentials out of source control. Provide them via the `set_cch_credentials` tool during a session or export `CCH_CLIENT_ID`, `CCH_CLIENT_SECRET`, `CCH_INTEGRATOR_KEY`, and `CCH_REFRESH_TOKEN` before launching the server. Never store refreshed tokens in Git; rotate secrets promptly if exposed.
