@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
title XAI Desktop

rem 1) 优先启动 Electron 客户端（需先在本目录执行 npm install）
if exist "node_modules\electron\dist\electron.exe" (
  start "" "node_modules\electron\dist\electron.exe" .
  exit /b 0
)
if exist "node_modules\.bin\electron.cmd" (
  start "" cmd /c "node_modules\.bin\electron.cmd ."
  exit /b 0
)

rem 2) 没有 Electron 时：启动本地服务并用默认浏览器打开同一个 XAI Desktop 界面
echo Electron 未安装，正在启动本地 XAI 服务并打开浏览器版本...
if exist "..\.venv\Scripts\python.exe" (
  start "" "..\.venv\Scripts\python.exe" "..\server\app.py"
) else (
  start "" python "..\server\app.py"
)
timeout /t 3 /nobreak >nul
start "" "http://127.0.0.1:4350/"
endlocal
