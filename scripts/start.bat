@echo off
chcp 65001 >nul
setlocal
set ROOT=%~dp0..
cd /d "%ROOT%\apps\fenshi"
if not exist "%ROOT%\logs" mkdir "%ROOT%\logs"
for /f "tokens=1-3 delims=/- " %%a in ("%date%") do set TODAY=%%a%%b%%c
set LOG=%ROOT%\logs\server_%TODAY%.log

echo ============================================
echo  辅助交易系统 · 分时复盘
echo  目录：%ROOT%
echo  日志：%LOG%
echo  停止：Ctrl+C 或 scripts\stop.bat
echo ============================================
echo.

python -u server.py --port 8773 --log "%LOG%" %*
if errorlevel 1 (
  echo.
  echo [启动失败] 检查是否已占用 8773：scripts\status.bat
  pause
)
endlocal
