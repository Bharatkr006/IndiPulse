# Zero-Config Local Startup Script (SQLite + APScheduler + Next.js)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $root

Write-Host "Starting FastAPI backend (SQLite auto-init & APScheduler active) on http://127.0.0.1:8000..."
Start-Process -FilePath "$root\backend\.venv\Scripts\python.exe" -ArgumentList "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000" -WorkingDirectory "$root\backend"

Write-Host "Starting Next.js frontend on http://127.0.0.1:3000..."
Start-Process -FilePath "npm.cmd" -ArgumentList "run", "dev" -WorkingDirectory "$root\frontend"

Write-Host "IndiPulse IPO Platform running! Open http://127.0.0.1:3000"
