Param(
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]] $DevArgs
)

$uvExists = Get-Command uv -ErrorAction SilentlyContinue
if (-not $uvExists) {
    Write-Error "uv not found on PATH. Install uv from https://github.com/astral-sh/uv"
    exit 127
}

$repoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $repoRoot

try {
    uv sync --frozen
} catch {
    uv sync
}

uv run mcp devserver main:mcp --transport stdio @DevArgs
