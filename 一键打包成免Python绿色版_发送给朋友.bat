@echo off
cd /d "%~dp0"
chcp 65001 >nul
title Sakura Studio - Standalone Bundler

echo =======================================================
echo Sakura Studio - Standalone Bundler v2.0
echo =======================================================
echo.
echo Notice: Building standalone portable package...
echo Notice: Your friend will NOT need Python installed!
echo.

if exist "venv\Scripts\python.exe" goto RUN_VENV_BUILD

python --version >nul 2>&1
if %errorlevel% equ 0 goto RUN_SYS_BUILD

py --version >nul 2>&1
if %errorlevel% equ 0 goto RUN_PY_BUILD

echo Error: Python not found on your system!
pause
exit /b

:RUN_VENV_BUILD
echo Status: Using local venv to build portable package...
venv\Scripts\python.exe build_exe.py
goto END_BUILD

:RUN_SYS_BUILD
echo Status: Using system python to build portable package...
python build_exe.py
goto END_BUILD

:RUN_PY_BUILD
echo Status: Using py launcher to build portable package...
py build_exe.py
goto END_BUILD

:END_BUILD
echo.
echo =======================================================
echo Success: Standalone package created in dist/ folder!
echo =======================================================
pause
