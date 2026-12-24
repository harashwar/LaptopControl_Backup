$ErrorActionPreference = "Stop"
Push-Location "$PSScriptRoot\..\windows_agent"
try {
    python main.py
} finally {
    Pop-Location
}
