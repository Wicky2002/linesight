# LineSight dev helper for Windows PowerShell.
#   .\scripts\dev.ps1 setup     # create venv + install backend and frontend deps
#   .\scripts\dev.ps1           # run backend (:8000) and frontend (:5173) together
#   .\scripts\dev.ps1 test | lint | smoke | seed
param([string]$Task = "dev")
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Bin = Join-Path $Root "backend\.venv\Scripts"

switch ($Task) {
  "setup" {
    python -m venv (Join-Path $Root "backend\.venv")
    & "$Bin\pip.exe" install -r (Join-Path $Root "backend\requirements-dev.txt")
    Push-Location (Join-Path $Root "frontend"); npm install; Pop-Location
  }
  "dev" {
    $api = Start-Process -PassThru -NoNewWindow -WorkingDirectory (Join-Path $Root "backend") `
      -FilePath "$Bin\uvicorn.exe" -ArgumentList "app.main:app", "--reload", "--port", "8000"
    try { Push-Location (Join-Path $Root "frontend"); npm run dev } finally { Pop-Location; Stop-Process -Id $api.Id -ErrorAction SilentlyContinue }
  }
  "test"  { Push-Location (Join-Path $Root "backend"); & "$Bin\pytest.exe" -q; Pop-Location }
  "lint"  {
    & "$Bin\ruff.exe" check (Join-Path $Root "backend") --exclude backend/.venv
    & "$Bin\ruff.exe" format --check (Join-Path $Root "backend") --exclude backend/.venv
    Push-Location (Join-Path $Root "frontend"); npm run lint; npx tsc -b; Pop-Location
  }
  "smoke" { & "$Bin\python.exe" (Join-Path $Root "backend\scripts\smoke_gemini.py") }
  "seed"  { & "$Bin\python.exe" (Join-Path $Root "backend\scripts\seed.py") }
  default { Write-Host "Unknown task '$Task'. Use: setup | dev | test | lint | smoke | seed" }
}
