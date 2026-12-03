@echo off
rem ============================================================
rem  Tudou Chaoxing - launcher
rem  Messages are ASCII on purpose (cmd.exe on a cp936 console mangles
rem  UTF-8 multi-byte lines). But the GUI filename IS Chinese, so we
rem  must switch the console to UTF-8 first - otherwise the literal
rem  below is read as GBK garbage and "if not exist" always fails.
rem ============================================================
chcp 65001 >nul 2>nul
setlocal EnableExtensions
cd /d "%~dp0"
title Tudou Chaoxing - Config Tool

rem ---------- 0) 目录完整性（在 ZIP 里直接双击会走到这里） ----------
rem GUI 文件名用通配符解析，别把中文硬编码进 bat：
rem 控制台代码页不是 65001 时，中文文件名的字节会被按 GBK 读成乱码，永远找不到文件。
set "GUI="
for %%F in (*.pyw) do if not defined GUI set "GUI=%%F"
if not defined GUI goto missing_files
if not exist "main.py" goto missing_files

rem ---------- 1) 找可用的 Python（跳过 WindowsApps 占位版） ----------
call :resolve_python
if not defined PYEXE goto no_python

rem 同目录下的 pythonw.exe，没有就退回 python.exe（会带一个黑框）
set "PYW=%PYEXE:python.exe=pythonw.exe%"
if not exist "%PYW%" set "PYW=%PYEXE%"

rem ---------- 2) 自检：GUI 的两个前提 ----------
"%PYEXE%" -c "import tkinter" >nul 2>nul
if errorlevel 1 goto no_tk

"%PYEXE%" -m py_compile "%GUI%" >nul 2>nul
if errorlevel 1 goto bad_syntax

rem ---------- 3) 启动，并用 gui_error.log 探测是否秒崩 ----------
if exist "gui_error.log" del "gui_error.log" >nul 2>nul
start "" "%PYW%" "%GUI%"
ping -n 5 127.0.0.1 >nul
if exist "gui_error.log" goto launch_failed
exit /b 0

rem ------------------------------------------------------------
:missing_files
echo.
echo   [X] Cannot find the GUI file (look for these two in this folder):
echo.
echo   Two common reasons:
echo     1) You double-clicked the .bat INSIDE the zip file. Unzip first,
echo        then run it from the unzipped folder.
echo     2) The download was incomplete - re-download the ZIP.
echo.
echo   Need the .pyw file and main.py in this folder.
echo.
echo   Current folder: %CD%
echo.
pause
exit /b 1

:no_python
echo.
echo   No usable Python found.
echo   Downloading Python from a China mirror (no python.org needed)...
echo.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\get_python.ps1"
if errorlevel 1 goto python_failed
echo.
echo   Python installed. Starting the config tool...
rem 刚装完的 Python 不在当前进程的 PATH 里，where 查不到，必须走 resolve_python
call :resolve_python
if not defined PYEXE goto python_failed
set "PYW=%PYEXE:python.exe=pythonw.exe%"
if not exist "%PYW%" set "PYW=%PYEXE%"
start "" "%PYW%" "%GUI%"
ping -n 5 127.0.0.1 >nul
if exist "gui_error.log" goto launch_failed
echo.
echo   If nothing opened, close this window and run 一键配置.bat again.
pause
exit /b 0

:python_failed
echo.
echo   [X] Python install failed - see the message above.
echo   You can also run 安装Python.bat manually, then try again.
echo.
pause
exit /b 1

:no_tk
echo.
echo   [X] This Python has no tkinter (the GUI toolkit).
echo.
echo   That means it was installed WITHOUT tcl/tk. Fix it by running:
echo       "%~dp0安装Python.bat"
echo   (it installs a complete Python 3.12 from a China mirror)
echo.
pause
exit /b 1

:bad_syntax
echo.
echo   [X] The GUI file is broken (syntax error).
echo   The download is probably corrupted - re-download the ZIP.
echo.
pause
exit /b 1

:launch_failed
echo.
echo   [X] The GUI started but crashed immediately.
echo   Error details were written to:
echo       %CD%\gui_error.log
echo.
type "gui_error.log" 2>nul
echo.
echo   Send that file to the author, or try 安装环境.bat first.
echo.
pause
exit /b 1

rem :resolve_python - PATH -> py launcher -> common install dirs
rem 刚装完 Python 时当前进程的 PATH 是旧的，where 一定查不到，
rem 所以必须有后两级兜底，否则「装好了却说你装失败」。
:resolve_python
set "PYEXE="
call :find_py python.exe
if defined PYEXE exit /b 0

rem py 启动器（装 Python 时 Include_launcher=1，py.exe 固定在 C:\Windows\py.exe）
set "PYTMP=%TEMP%\td_py_path.txt"
if exist "%PYTMP%" del "%PYTMP%" >nul 2>nul
py -3 -c "import sys;print(sys.executable)" >"%PYTMP%" 2>nul
if not errorlevel 1 set /p PYEXE=<"%PYTMP%"
if exist "%PYTMP%" del "%PYTMP%" >nul 2>nul
if defined PYEXE if not exist "%PYEXE%" set "PYEXE="
if defined PYEXE exit /b 0

rem 常见安装位置（py 启动器也被拦掉时的最后一招）
call :find_py pythonw.exe
if defined PYEXE set "PYEXE=%PYEXE:pythonw.exe=python.exe%"
exit /b 0

rem :find_py - first match that is NOT the Microsoft Store stub
:find_py
set "PYEXE="
for /f "delims=" %%i in ('where %~1 2^>nul') do call :accept_exe "%%i"
exit /b 0

:accept_exe
if defined PYEXE exit /b 0
echo %~1 | findstr /i "WindowsApps" >nul
if errorlevel 1 set "PYEXE=%~1"
exit /b 0
