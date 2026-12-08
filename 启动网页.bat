@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 正在打开 Twins 展示页...
start "" "%~dp0web\index.html"
