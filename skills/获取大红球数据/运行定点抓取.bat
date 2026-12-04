@echo off
chcp 65001 >nul
cd /d "%~dp0..\..\.."
echo ============================================
echo  获取大红球数据 - 定点功能（全市场原始归档）
echo  当天已跑过会自动跳过；需要重抓请加 --force
echo ============================================
python "skills\获取大红球数据\scripts\bigorder.py" scheduled %*
echo.
pause
