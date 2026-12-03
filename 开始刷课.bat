@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
title TudouChaoxing - Run

rem ==== find python ====
set "PY="
where python.exe >nul 2>nul && set "PY=python"
if not defined PY (
  py -3 -c "import sys" >nul 2>nul && set "PY=py -3"
)
if not defined PY (
  echo [ERROR] Python not found.
  echo Please double-click 一键配置.bat once - it installs Python for you.
  pause
  exit /b 1
)

if not exist "config.ini" (
  echo [ERROR] config.ini not found.
  echo Open 一键配置.bat, fill in account and key, click Save first.
  pause
  exit /b 1
)

echo Starting... keep this window open. Ctrl+C to stop.
echo Log: chaoxing.log
echo.
%PY% main.py -c config.ini %*
echo.
echo Finished. Press any key to close.
pause >nul
