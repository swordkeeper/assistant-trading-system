@echo off
chcp 936 >nul
setlocal
set ROOT=%~dp0..
cd /d "%ROOT%\apps\fenshi"
if not exist "%ROOT%\logs" mkdir "%ROOT%\logs"
set TODAY=%date:~0,4%%date:~5,2%%date:~8,2%
set LOG=%ROOT%\logs\server_%TODAY%.log%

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
  echo [启动失败] 检查 8773 是否被占用：scripts\status.bat
  pause
)
endlocal
