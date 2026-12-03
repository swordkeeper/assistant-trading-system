@echo off
chcp 65001 >nul
echo 正在停止 8773 上的分时服务...
for /f "tokens=5" %%p in ('netstat -ano ^| findstr ":8773 " ^| findstr LISTENING') do (
  echo   kill PID %%p
  taskkill /PID %%p /F >nul 2>&1
)
echo 完成。
timeout /t 1 >nul
