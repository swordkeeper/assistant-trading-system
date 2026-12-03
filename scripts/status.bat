@echo off
chcp 936 >nul
setlocal enabledelayedexpansion
set ROOT=%~dp0..
echo ==== 个股分时服务 8773 ====
set FOUND=0
for /f "tokens=5" %%p in ('netstat -ano ^| findstr ":8773 " ^| findstr LISTENING') do (
  echo   LISTENING  PID=%%p
  set FOUND=1
)
if "!FOUND!"=="0" echo   未监听（运行 scripts\start.bat 启动）

echo.
echo ==== 版本 / git ====
type "%ROOT%\VERSION"
cd /d "%ROOT%"
git log --oneline -3 2>nul
git status --short 2>nul

echo.
echo ==== 分时缓存 ====
dir /b "%ROOT%\apps\fenshi\cache\fenshi\*.json" 2>nul | find /c ".json" > "%TEMP%\_fenshi_cache_count.txt"
set /p FSC=<"%TEMP%\_fenshi_cache_count.txt"
echo   %FSC% 份

echo.
echo ==== 今天日志尾部 ====
set TODAY=%date:~0,4%%date:~5,2%%date:~8,2%
if exist "%ROOT%\logs\server_%TODAY%.log" (
  python "%ROOT%\scripts\tail_log.py" "%ROOT%\logs\server_%TODAY%.log" 12
) else (
  echo   今天没有日志
)
endlocal
