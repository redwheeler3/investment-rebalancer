<# Start the historical dashboard locally. Demo mode uses synthetic records only. #>
param([switch]$Demo, [string]$SetupGoogle)
$ErrorActionPreference = 'Stop'
$python = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw 'Create the dashboard environment first. See README.md, Dashboard development.'
}
if ($SetupGoogle) {
    if ($Demo) { throw 'Choose setup or demo mode.' }
    $client = (Resolve-Path -LiteralPath $SetupGoogle).Path
}
Push-Location -LiteralPath $PSScriptRoot
try {
    if ($SetupGoogle) {
        & $python -B -m src.dashboard.setup_google $client
        if ($LASTEXITCODE -ne 0) { throw 'Google setup did not complete.' }
        return
    }
    $options = @(if ($Demo) { '--demo' })
    Write-Host 'Household investments · http://localhost:8010'
    & $python -B -m src.dashboard.web @options
    if ($LASTEXITCODE -ne 0) { throw 'Dashboard startup failed.' }
} finally {
    Pop-Location
}
