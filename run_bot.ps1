# Watchdog: giữ bot Zalo luôn chạy, tự khởi động lại khi thoát/crash.
# Chạy tay:  powershell -ExecutionPolicy Bypass -File .\run_bot.ps1
# Hoặc để tự chạy khi mở máy: chạy setup_autostart.ps1 một lần.

$ErrorActionPreference = 'Continue'
$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $dir

$py = Join-Path $dir 'venv\Scripts\python.exe'
if (-not (Test-Path $py)) { $py = 'python' }  # dự phòng nếu chưa có venv

Write-Host "[$(Get-Date)] Watchdog bắt đầu. Thư mục: $dir"

while ($true) {
    Write-Host "[$(Get-Date)] Khởi động bot..."
    & $py -u main_selenium.py
    $code = $LASTEXITCODE
    Write-Host "[$(Get-Date)] Bot đã thoát (exit=$code). Khởi động lại sau 10 giây... (Ctrl+C để dừng hẳn)"
    Start-Sleep -Seconds 10
}
