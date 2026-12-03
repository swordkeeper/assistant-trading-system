@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion
echo ==== 端口 8773 ====
netstat -ano | findstr ":8773 " | findstr LISTENING
if errorlevel 1 (
  echo   未监听（服务没启动）
) else (
  for /f "tokens=5" %%p in ('netstat -ano ^| findstr ":8773 " ^| findstr LISTENING') do (
    echo   PID %%p
  )
)
echo.
echo ==== 版本 / 分支 ====
type "%~dp0..\VERSION"
cd /d "%~dp0.."
git log --oneline -3 2>nul
git status --short 2>nul
echo.
echo ==== 缓存 ====
dir /b "%~dp0..\apps\fenshi\cache\fenshi\*.json" 2>nul | find /c ".json"
echo.
echo ==== 今天日志尾部 ====
for /f "tokens=1-3 delims=/- " %%a in ("%date%") do set TODAY=%%a%%b%%c
if exist "%~dp0..\logs\server_%TODAY%.log" (
  powershell -NoProfile -Command "Get-Content -Tail 12 -Encoding UTF8 '%~dp0..\logs\server_%TODAY%.log'"
) else (
  echo   今天没有日志
)
endlocal
