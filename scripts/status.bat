@echo off
chcp 936 >nul
setlocal
set ROOT=%~dp0..
echo ==== 端口 8773 ====
netstat -ano | findstr ":8773 " | findstr LISTENING
if errorlevel 1 echo   未监听（服务没启动）

echo.
echo ==== 版本 / git ====
type "%ROOT%\VERSION"
cd /d "%ROOT%"
git log --oneline -3 2>nul
git status --short 2>nul

echo.
echo ==== 缓存文件数 ====
dir /b "%ROOT%\apps\fenshi\cache\fenshi\*.json" 2>nul | find /c ".json"

echo.
echo ==== 今天日志尾部 ====
set TODAY=%date:~0,4%%date:~5,2%%date:~8,2%
python "%ROOT%\scripts\tail_log.py" "%ROOT%\logs\server_%TODAY%.log" 12
endlocal
