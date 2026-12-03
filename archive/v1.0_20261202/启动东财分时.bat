@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 东财盘中分时（push2his / trends2）
echo 不需要通达信客户端，联网即可；当日分时含集合竞价成交。
echo.
set /p CODE=请输入股票代码（如 002771，直接回车用 002771）:
if "%CODE%"=="" set CODE=002771
echo.
echo 启动服务 http://127.0.0.1:8773/?code=%CODE%
start "" "http://127.0.0.1:8773/?code=%CODE%&source=em"
python server.py --port 8773 --no-open
pause
