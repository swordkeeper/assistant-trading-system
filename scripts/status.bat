@echo off
chcp 936 >nul
setlocal enabledelayedexpansion
set ROOT=%~dp0..
echo ==== ¶Ë¿Ú ====
for %%P in (8771 8773) do (
  set FOUND=0
  for /f "tokens=5" %%p in ('netstat -ano ^| findstr ":%%P " ^| findstr LISTENING') do (
    echo   %%P LISTENING  PID=%%p
    set FOUND=1
  )
  if "!FOUND!"=="0" echo   %%P Î´¼àÌý
)

echo.
echo ==== °æ±¾ / git ====
type "%ROOT%\VERSION"
cd /d "%ROOT%"
git log --oneline -3 2>nul
git status --short 2>nul

echo.
echo ==== »º´æ ====
dir /b "%ROOT%\apps\fenshi\cache\fenshi\*.json" 2>nul | find /c ".json" > "%TEMP%\_c1.txt"
set /p FSC=<"%TEMP%\_c1.txt"
echo   ·ÖÊ±»º´æ %FSC% ·Ý
endlocal
