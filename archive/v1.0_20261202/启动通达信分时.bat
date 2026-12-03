@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 通达信分时图 · 本地服务（默认 8773）
echo 需要先启动并登录通达信客户端（TQ 端口 17709）
echo.
python server.py
pause
