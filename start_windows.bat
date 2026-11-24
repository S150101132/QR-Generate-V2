@echo off
setlocal
cd /d "%~dp0"
set "PYTHON_EXE=%~dp0.venv-windows\Scripts\python.exe"
if not exist "%PYTHON_EXE%" goto :setup
"%PYTHON_EXE%" -c "import tkinter, customtkinter, tkinterdnd2, PIL, qrcode" >nul 2>nul
if not errorlevel 1 goto :run
:setup
call "%~dp0setup_windows.bat"
if errorlevel 1 goto :fail
:run
"%PYTHON_EXE%" "%~dp0app_main.py"
if errorlevel 1 goto :fail
exit /b 0
:fail
echo Application failed. See the messages above.
pause
exit /b 1
