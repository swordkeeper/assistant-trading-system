@echo off
chcp 936 >nul
echo 正在停止本项目服务...
for %%P in (8771 8773) do (
  for /f "tokens=5" %%p in ('netstat -ano ^| findstr ":%%P " ^| findstr LISTENING') do (
    echo   端口 %%P -^> kill PID %%p
    taskkill /PID %%p /F >nul 2>&1
  )
)
echo 完成。
timeout /t 1 >nul
