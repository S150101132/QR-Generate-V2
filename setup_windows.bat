@echo off
setlocal
cd /d "%~dp0"
set "PYTHON_EXE=%~dp0.venv-windows\Scripts\python.exe"
if exist "%PYTHON_EXE%" goto :install
py -3 -c "import sys; assert sys.version_info >= (3, 10)" >nul 2>nul
if not errorlevel 1 (
    py -3 -m venv .venv-windows
) else (
    python -c "import sys; assert sys.version_info >= (3, 10)" >nul 2>nul
    if errorlevel 1 (
        echo Python 3.10 or newer is required. Install Python with Tcl/Tk from python.org.
        exit /b 1
    )
    python -m venv .venv-windows
)
if errorlevel 1 exit /b 1
:install
"%PYTHON_EXE%" -m pip --version >nul 2>nul
if errorlevel 1 (
    "%PYTHON_EXE%" -m ensurepip --upgrade
    if errorlevel 1 exit /b 1
)
"%PYTHON_EXE%" -m pip install -r requirements.txt
if errorlevel 1 exit /b 1
"%PYTHON_EXE%" -c "import tkinter, customtkinter, tkinterdnd2, PIL, qrcode"
exit /b %errorlevel%
