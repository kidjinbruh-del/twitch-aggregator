@echo off
REM ============================================================
REM  Twitch Aggregator — Start Script (Windows)
REM  Launches backend (FastAPI) and frontend (Vite) in parallel
REM  Uses a local venv (backend\venv) with Python 3.10/3.11
REM ============================================================

echo ============================================
echo   Twitch Aggregator - Starting...
echo ============================================
echo.

REM Check Python
where python >nul 2>&1
if %errorlevel% neq 0 (
    echo [ERROR] Python not found. Install Python 3.10+.
    pause
    exit /b 1
)

REM Check Node
where node >nul 2>&1
if %errorlevel% neq 0 (
    echo [ERROR] Node.js not found. Install Node.js 18+.
    pause
    exit /b 1
)

REM Create venv if missing (pinned deps need Python <=3.12)
if not exist "backend\venv\Scripts\python.exe" (
    echo [INFO] Creating virtual environment (backend\venv)...
    cd backend
    python -m venv venv
    cd ..
    echo.
)

REM Install backend deps into venv if needed
if not exist "backend\venv\Lib\site-packages\fastapi" (
    echo [INFO] Installing backend dependencies...
    cd backend
    venv\Scripts\python.exe -m pip install --upgrade pip
    venv\Scripts\python.exe -m pip install -r requirements.txt
    cd ..
    echo.
)

REM Install frontend deps if needed
if not exist "frontend\node_modules" (
    echo [INFO] Installing frontend dependencies...
    cd frontend
    npm install
    cd ..
    echo.
)

echo [INFO] Starting backend on http://127.0.0.1:8000
echo [INFO] Starting frontend on http://localhost:5173
echo.
echo Open http://localhost:5173 in your browser.
echo Press Ctrl+C in both windows to stop.
echo.

REM Start backend in a new window (using the project venv)
start "Twitch Aggregator - Backend" cmd /k "cd /d c:\parser\backend && venv\Scripts\python.exe run.py"

REM Start frontend in a new window
start "Twitch Aggregator - Frontend" cmd /k "cd /d c:\parser\frontend && npm run dev"

REM Open browser after 3 seconds
timeout /t 3 /nobreak >nul
start http://localhost:5173

echo.
echo Backend and Frontend started in separate windows.
echo Close this window or press any key to exit.
pause >nul
