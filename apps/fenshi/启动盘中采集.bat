@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 通达信盘中分时采集（快照逐分钟落盘）
echo 需要先启动并登录通达信客户端（TQ 端口 17709）
echo.
set /p CODE=请输入股票代码（如 002771）:
echo.
echo 采集开始，按 Ctrl+C 停止；到 15:02 自动结束。
python live_collect.py %CODE% --interval 3
pause
