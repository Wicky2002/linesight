# LineSight dev helper for Windows PowerShell.
#   .\scripts\dev.ps1 setup     # create venv + install backend and frontend deps
#   .\scripts\dev.ps1           # run backend (:8000) and frontend (:5173) together
#   .\scripts\dev.ps1 test | lint | smoke | seed
param([string]$Task = "dev")
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Bin = Join-Path $Root "backend\.venv\Scripts"

function Get-Python312 {
  # Prefer the Python launcher's 3.12 when installed; else fall back to `python`.
  $pyLauncher = Get-Command py -ErrorAction SilentlyContinue
  if ($pyLauncher) {
    try {
      $ver = & py -3.12 -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')" 2>$null
      if ($ver -match '^3\.12') {
        return @{ Exe = "py"; Args = @("-3.12") }
      }
    } catch { }
  }
  $python = Get-Command python -ErrorAction SilentlyContinue
  if (-not $python) {
    throw "Python not found. Install Python 3.12 from https://www.python.org/downloads/"
  }
  return @{ Exe = "python"; Args = @() }
}

function Warn-If-Not-312 {
  $pythonExe = Join-Path $Bin "python.exe"
  if (-not (Test-Path $pythonExe)) { return }
  $ver = & $pythonExe -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}')"
  if ($ver -notmatch '^3\.12\.') {
    Write-Host "WARNING: backend\.venv is Python $ver, but LineSight needs 3.12." -ForegroundColor Yellow
    Write-Host "Install 3.12 from https://www.python.org/downloads/ then delete backend\.venv and re-run: .\scripts\dev.ps1 setup" -ForegroundColor Yellow
  }
}

switch ($Task) {
  "setup" {
    $py = Get-Python312
    $shown = if ($py.Args.Count) { "py $($py.Args -join ' ')" } else { $py.Exe }
    Write-Host "Using Python: $shown"
    & $py.Exe @($py.Args + @("-m", "venv", (Join-Path $Root "backend\.venv")))
    Warn-If-Not-312
    & "$Bin\pip.exe" install -r (Join-Path $Root "backend\requirements-dev.txt")
    Push-Location (Join-Path $Root "frontend"); npm install; Pop-Location
  }
  "dev" {
    Warn-If-Not-312
    $api = Start-Process -PassThru -NoNewWindow -WorkingDirectory (Join-Path $Root "backend") `
      -FilePath "$Bin\uvicorn.exe" -ArgumentList "app.main:app", "--reload", "--port", "8000"
    try { Push-Location (Join-Path $Root "frontend"); npm run dev } finally { Pop-Location; Stop-Process -Id $api.Id -ErrorAction SilentlyContinue }
  }
  "test"  { Warn-If-Not-312; Push-Location (Join-Path $Root "backend"); & "$Bin\pytest.exe" -q; Pop-Location }
  "lint"  {
    Warn-If-Not-312
    & "$Bin\ruff.exe" check (Join-Path $Root "backend") --exclude backend/.venv
    & "$Bin\ruff.exe" format --check (Join-Path $Root "backend") --exclude backend/.venv
    Push-Location (Join-Path $Root "frontend"); npm run lint; npx tsc -b; Pop-Location
  }
  "smoke" { Warn-If-Not-312; & "$Bin\python.exe" (Join-Path $Root "backend\scripts\smoke_gemini.py") }
  "seed"  { Warn-If-Not-312; & "$Bin\python.exe" (Join-Path $Root "backend\scripts\seed.py") }
  default { Write-Host "Unknown task '$Task'. Use: setup | dev | test | lint | smoke | seed" }
}
