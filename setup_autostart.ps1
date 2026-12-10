# Đặt bot tự chạy mỗi khi bạn đăng nhập Windows (không cần quyền admin).
# Cách dùng:  powershell -ExecutionPolicy Bypass -File .\setup_autostart.ps1
# Gỡ tự chạy:  powershell -ExecutionPolicy Bypass -File .\setup_autostart.ps1 -Remove

param([switch]$Remove)

$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
$watchdog = Join-Path $dir 'run_bot.ps1'
$startup = [Environment]::GetFolderPath('Startup')          # %APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup
$lnkPath = Join-Path $startup 'ZaloGiaSuBot.lnk'

if ($Remove) {
    if (Test-Path $lnkPath) { Remove-Item $lnkPath -Force; Write-Host "Đã gỡ tự chạy: $lnkPath" }
    else { Write-Host "Không có mục tự chạy nào để gỡ." }
    return
}

if (-not (Test-Path $watchdog)) { Write-Error "Không thấy run_bot.ps1 tại $watchdog"; return }

# Tạo shortcut trong thư mục Startup, gọi watchdog ẩn cửa sổ PowerShell.
$ws = New-Object -ComObject WScript.Shell
$lnk = $ws.CreateShortcut($lnkPath)
$lnk.TargetPath = (Get-Command powershell.exe).Source
$lnk.Arguments  = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Minimized -File `"$watchdog`""
$lnk.WorkingDirectory = $dir
$lnk.WindowStyle = 7     # minimized
$lnk.Description = "Zalo Gia Su Bot - tu chay khi dang nhap Windows"
$lnk.Save()

Write-Host "Đã đặt tự chạy khi đăng nhập Windows:"
Write-Host "  $lnkPath"
Write-Host "Bot sẽ tự bật lần sau khi bạn khởi động/đăng nhập máy."
Write-Host "Muốn gỡ: chạy lại script này với tham số -Remove"
