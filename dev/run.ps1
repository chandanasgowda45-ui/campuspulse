# CampusPulse Application Startup Script (PowerShell)
# Usage: .\run.ps1 [-Port 5000] [-ShowCameraWindow]

param (
    [int]$Port = 5000,
    [switch]$ShowCameraWindow
)

$ErrorActionPreference = "Stop"

Write-Host "==========================================" -ForegroundColor Cyan
Write-Host "   CampusPulse Smart Campus Energy System  " -ForegroundColor Cyan
Write-Host "==========================================" -ForegroundColor Cyan

# Check Python environment
$PythonPath = ".\.venv\Scripts\python.exe"
if (-not (Test-Path $PythonPath)) {
    Write-Warning "Virtual environment not found at .\.venv. Falling back to system python."
    $PythonPath = "python"
}

if ($ShowCameraWindow) {
    Write-Host "[+] Desktop camera preview window enabled (SHOW_CAMERA_WINDOW=1)" -ForegroundColor Green
    $env:SHOW_CAMERA_WINDOW = "1"
}

Write-Host "[*] Starting CampusPulse server on http://127.0.0.1:$Port" -ForegroundColor Green
& $PythonPath app.py
