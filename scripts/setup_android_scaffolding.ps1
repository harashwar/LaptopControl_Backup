$ErrorActionPreference = "Stop"
$AndroidDir = Resolve-Path "$PSScriptRoot\..\android_app"
Push-Location $AndroidDir
try {
    if (-not (Get-Command flutter -ErrorAction SilentlyContinue)) {
        Write-Error "Flutter SDK is not on PATH. Install Flutter first and re-run this script."
    }

    $BackupDir = Join-Path $AndroidDir ".backup_before_scaffolding"
    New-Item -ItemType Directory -Force -Path $BackupDir | Out-Null
    Copy-Item -Recurse -Force "lib" (Join-Path $BackupDir "lib")
    Copy-Item -Recurse -Force "test" (Join-Path $BackupDir "test")
    Copy-Item -Force "pubspec.yaml" (Join-Path $BackupDir "pubspec.yaml")

    flutter create --platforms=android --project-name laptop_control .

    # Restore preserved app files in case flutter create touched any template
    Copy-Item -Recurse -Force (Join-Path $BackupDir "lib\*") "lib"
    Copy-Item -Recurse -Force (Join-Path $BackupDir "test\*") "test"
    Copy-Item -Force (Join-Path $BackupDir "pubspec.yaml") "pubspec.yaml"

    Write-Host "Android scaffolding generated. Verify android/app/src/main/AndroidManifest.xml includes:"
    Write-Host "  - android.permission.INTERNET"
    Write-Host "  - android.permission.CAMERA"
    Write-Host "  - android.permission.ACCESS_WIFI_STATE"
    Write-Host "  - android.permission.CHANGE_WIFI_MULTICAST_STATE"
    Write-Host "  - android:usesCleartextTraffic=`"true`" (for Phase 1 LAN http:// and ws://)"
} finally {
    Pop-Location
}
