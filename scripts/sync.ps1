Param(
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]] $UvArgs
)

$uvExists = Get-Command uv -ErrorAction SilentlyContinue
if (-not $uvExists) {
    Write-Error "uv not found on PATH. Install uv from https://github.com/astral-sh/uv"
    exit 127
}

$repoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $repoRoot

uv sync @UvArgs
