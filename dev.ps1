<# Start the historical dashboard locally. Demo mode uses synthetic records only. #>
param([switch]$Demo)
$ErrorActionPreference = 'Stop'
$python = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw 'Create the dashboard environment first. See README.md, Dashboard development.'
}
Push-Location -LiteralPath $PSScriptRoot
try {
    $options = @(if ($Demo) { '--demo' })
    Write-Host 'Household investments · http://localhost:8010'
    & $python -B -m src.dashboard.web @options
    if ($LASTEXITCODE -ne 0) { throw 'Dashboard startup failed.' }
} finally {
    Pop-Location
}
