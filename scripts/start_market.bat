@echo off
chcp 936 >nul
setlocal
set ROOT=%~dp0..
cd /d "%ROOT%\apps\market"
if not exist "%ROOT%\logs" mkdir "%ROOT%\logs"
set TODAY=%date:~0,4%%date:~5,2%%date:~8,2%
set LOG=%ROOT%\logs\market_%TODAY%.log%

echo ============================================
echo  辅助交易系统 · 大盘盘面
echo  目录：%ROOT%\apps\market
echo  地址：http://127.0.0.1:8771/
echo  日志：%LOG%
echo  停止：Ctrl+C 或 scripts\stop.bat
echo ============================================
echo.

set MARKET_NO_BROWSER=1
python -u market_server.py > "%LOG%" 2>&1
if errorlevel 1 (
  echo.
  echo [启动失败] 检查 8771 是否被占用：scripts\status.bat
  pause
)
endlocal
