$ErrorActionPreference = "Stop"
Push-Location "$PSScriptRoot\..\windows_agent"
try {
    $env:PYTHONPATH = "."
    python -m pytest -v
} finally {
    Pop-Location
}
