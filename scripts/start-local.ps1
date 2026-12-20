param(
    [ValidateRange(1024,65535)][int]$Port = 8002,
    [ValidateSet('Core','Lightweight','Small','BgeSmall','Coder','Bge','Custom')][string]$Profile = 'Lightweight',
    [ValidateSet('small','coder','bge')][string[]]$Models = @(),
    [switch]$Isolated,
    [switch]$Check
)
$ErrorActionPreference = "Stop"
Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    if (-not (Test-Path -LiteralPath ".\.venv\Scripts\python.exe")) {
        throw "Missing virtual environment. See README.md"
    }
    $options = @('--port', $Port, '--profile', $Profile)
    if ($Isolated) { $options += '--isolated' }
    if ($Check) { $options += '--check' }
    if ($Models.Count) { $options += '--models'; $options += $Models }
    & .\.venv\Scripts\python.exe -B scripts/arclyn_local.py @options
    if ($LASTEXITCODE) { throw "Startup failed. Check memory, ports and installed dependencies." }
} finally {
    Pop-Location
}
