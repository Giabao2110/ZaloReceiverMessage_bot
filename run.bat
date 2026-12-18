@echo off
chcp 65001 > nul
echo ========================================================
echo       KHỞI ĐỘNG ZALO KEYWORD MONITOR & TELEGRAM BOT
echo ========================================================
echo.
cd /d "%~dp0"
if not exist "venv\Scripts\python.exe" (
    echo [LỖI] Không tìm thấy môi trường ảo venv.
    pause
    exit /b 1
)

echo Đang khởi chạy Selenium Monitor...
venv\Scripts\python.exe main_selenium.py
pause
