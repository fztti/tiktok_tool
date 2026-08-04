@echo off
cd /d "%~dp0"
chcp 65001 >nul
title Sakura Studio - AI Color Changer

echo =======================================================
echo Sakura Studio - AI Color Changer v2.0
echo Port: 38000
echo =======================================================
echo.

if exist "venv\Scripts\uvicorn.exe" goto RUN_APP

echo Status: Creating local virtual environment venv...
python -m venv venv >nul 2>&1
if exist "venv\Scripts\python.exe" goto INSTALL_DEPS

py -m venv venv >nul 2>&1
if exist "venv\Scripts\python.exe" goto INSTALL_DEPS

echo Error: Python environment not found!
echo Please install Python from https://www.python.org/
echo Or use the portable PyInstaller build for friends without Python.
pause
exit /b

:INSTALL_DEPS
echo Status: Installing required AI libraries from Tsinghua mirror...
echo Notice: Please wait 1-2 minutes, do not close this window...
venv\Scripts\pip.exe install --upgrade pip -i https://pypi.tuna.tsinghua.edu.cn/simple
venv\Scripts\pip.exe install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
if %errorlevel% neq 0 goto INSTALL_ERROR
echo Status: Installation complete!
goto RUN_APP

:INSTALL_ERROR
echo.
echo Error: Dependency installation failed! Please check your network or python version.
echo Notice: If you previously had a broken venv, please delete the venv folder and try again.
pause
exit /b

:RUN_APP
echo.
echo =======================================================
echo Ready: Launching server on http://127.0.0.1:38000
echo Notice: Please keep this console window open while using!
echo =======================================================
echo.
REM 设置 Playwright 浏览器路径
set PLAYWRIGHT_BROWSERS_PATH=%~dp0playwright_browsers
venv\Scripts\python.exe app.py
pause
