# ============================================================
#  Twitch Aggregator — Start Script (PowerShell)
#  Launches backend (FastAPI) and frontend (Vite) in parallel
#  Uses a local venv (backend\venv) with Python 3.10/3.11
# ============================================================

Write-Host "============================================" -ForegroundColor Cyan
Write-Host "  Twitch Aggregator - Starting..." -ForegroundColor Cyan
Write-Host "============================================" -ForegroundColor Cyan
Write-Host ""

# Check Python
$pythonOk = $false
try { $null = Get-Command python -ErrorAction Stop; $pythonOk = $true } catch {}

if (-not $pythonOk) {
    Write-Host "[ERROR] Python not found. Install Python 3.10+." -ForegroundColor Red
    Read-Host "Press Enter to exit"
    exit 1
}

# Check Node
$nodeOk = $false
try { $null = Get-Command node -ErrorAction Stop; $nodeOk = $true } catch {}

if (-not $nodeOk) {
    Write-Host "[ERROR] Node.js not found. Install Node.js 18+." -ForegroundColor Red
    Read-Host "Press Enter to exit"
    exit 1
}

# Create venv if missing (pinned deps need Python <=3.12)
if (-not (Test-Path "backend\venv\Scripts\python.exe")) {
    Write-Host "[INFO] Creating virtual environment (backend\venv)..." -ForegroundColor Yellow
    Push-Location backend
    python -m venv venv
    Pop-Location
    Write-Host ""
}

# Install backend deps into venv if needed
if (-not (Test-Path "backend\venv\Lib\site-packages\fastapi")) {
    Write-Host "[INFO] Installing backend dependencies..." -ForegroundColor Yellow
    Push-Location backend
    & ".\venv\Scripts\python.exe" -m pip install --upgrade pip
    & ".\venv\Scripts\python.exe" -m pip install -r requirements.txt
    Pop-Location
    Write-Host ""
}

# Install frontend deps if needed
if (-not (Test-Path "frontend\node_modules")) {
    Write-Host "[INFO] Installing frontend dependencies..." -ForegroundColor Yellow
    Push-Location frontend
    npm install
    Pop-Location
    Write-Host ""
}

Write-Host "[INFO] Starting backend on http://127.0.0.1:8000" -ForegroundColor Green
Write-Host "[INFO] Starting frontend on http://localhost:5173" -ForegroundColor Green
Write-Host ""
Write-Host "Open http://localhost:5173 in your browser." -ForegroundColor White
Write-Host ""

# Start backend in a new window (using the project venv)
Start-Process -FilePath "cmd" -ArgumentList "/k", "cd /d c:\parser\backend && venv\Scripts\python.exe run.py" -WindowStyle Normal

# Start frontend in a new window
Start-Process -FilePath "cmd" -ArgumentList "/k", "cd /d c:\parser\frontend && npm run dev" -WindowStyle Normal

# Open browser after 3 seconds
Start-Sleep -Seconds 3
Start-Process "http://localhost:5173"

Write-Host ""
Write-Host "Backend and Frontend started in separate windows." -ForegroundColor Green
