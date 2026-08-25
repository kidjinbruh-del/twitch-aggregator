# Запуск сайта в публичном режиме с этого компьютера.
# Вариант А (быстро, без домена): временная HTTPS-ссылка через Cloudflare Tunnel.
#   Требуется cloudflared:  winget install --id Cloudflare.cloudflared
#
# Использование:
#   powershell -ExecutionPolicy Bypass -File deploy\start-public.ps1
#   powershell ... start-public.ps1 -Tunnel      # + временная публичная ссылка

param([switch]$Tunnel)

$ErrorActionPreference = "Stop"
$root = Split-Path -PSScriptRoot -Parent

# --- frontend build (production) ---
Write-Host "[1/3] Сборка фронтенда..." -ForegroundColor Cyan
Push-Location "$root\frontend"
npm run build | Out-Null
Pop-Location

# --- backend on 0.0.0.0 ---
Write-Host "[2/3] Запуск бэкенда на 0.0.0.0:8080..." -ForegroundColor Cyan
$env:HOST = "0.0.0.0"
Start-Process -FilePath "$root\backend\venv\Scripts\python.exe" `
    -ArgumentList "run.py" -WorkingDirectory "$root\backend" -WindowStyle Hidden
Start-Sleep -Seconds 6

# LAN addresses for phones in the same Wi-Fi network
$ips = Get-NetIPAddress -AddressFamily IPv4 |
    Where-Object { $_.IPAddress -notlike "127.*" -and $_.IPAddress -notlike "169.254*" } |
    Select-Object -ExpandProperty IPAddress

Write-Host "[3/3] Готово!" -ForegroundColor Green
foreach ($ip in $ips) {
    Write-Host "  Локально / по Wi-Fi:  http://${ip}:8080"
}

if ($Tunnel) {
    $cf = Get-Command cloudflared -ErrorAction SilentlyContinue
    if (-not $cf) {
        Write-Warning "cloudflared не найден. Установите: winget install --id Cloudflare.cloudflared"
    } else {
        Write-Host "Запускаю публичный туннель (ссылка появится в окне cloudflared)..." -ForegroundColor Cyan
        Start-Process -FilePath "cloudflared" -ArgumentList "tunnel", "--url", "http://localhost:8080"
        Write-Host "Скопируйте https://*.trycloudflare.com из открывшегося окна и отправьте кому угодно."
    }
}
