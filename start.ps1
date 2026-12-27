$ErrorActionPreference = "Stop"
$BackendDir = Join-Path $PSScriptRoot "backend"
$VenvPython = Join-Path $BackendDir ".venv\Scripts\python.exe"

if (-not (Test-Path $VenvPython)) {
    Write-Error "Virtual environment not found at $VenvPython. Run setup first."
}

$AnacondaLibBin = "C:\Users\uvais\anaconda3\Library\bin"
if ((Test-Path $AnacondaLibBin) -and ($env:PATH -notlike "*$AnacondaLibBin*")) {
    $env:PATH = "$AnacondaLibBin;" + $env:PATH
}

Set-Location $BackendDir
Write-Host "Starting JP Immersion Player on http://127.0.0.1:8000/ui/ ..." -ForegroundColor Cyan
& $VenvPython -m uvicorn app.main:app --host 127.0.0.1 --port 8000
