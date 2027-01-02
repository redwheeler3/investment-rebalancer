<#
.SYNOPSIS
Run the console and dashboard tests with an isolated private-state path.
#>
[CmdletBinding()]
param(
    [Parameter(ValueFromRemainingArguments)]
    [string[]]$PytestArgs
)

$ErrorActionPreference = 'Stop'
$python = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw 'Create the dashboard environment first. See README.md, Dashboard development.'
}
$scratch = Join-Path $PSScriptRoot "temp/pytest-rebalancer-$([guid]::NewGuid())"
$previousState = $env:REBALANCER_STATE_DIR
Push-Location -LiteralPath $PSScriptRoot
try {
    $env:REBALANCER_STATE_DIR = Join-Path $scratch 'unused-state'
    & $python -B -m pytest -p no:cacheprovider --basetemp $scratch -q tests @PytestArgs
    if ($LASTEXITCODE -ne 0) { throw "Tests failed with exit code $LASTEXITCODE." }
} finally {
    $env:REBALANCER_STATE_DIR = $previousState
    Pop-Location
}
