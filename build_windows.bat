@echo off
setlocal
cd /d "%~dp0"

call "%~dp0setup_windows.bat"
if errorlevel 1 goto :fail
set "PYTHON_EXE=%~dp0.venv-windows\Scripts\python.exe"
"%PYTHON_EXE%" -m pip install pyinstaller
if errorlevel 1 goto :fail

"%PYTHON_EXE%" -m PyInstaller --noconfirm --onefile --windowed ^
    --name QRGenerator ^
    --collect-all customtkinter ^
    --collect-all PIL ^
    --collect-all qrcode ^
    --collect-all tkinterdnd2 ^
    --collect-all brotli ^
    --icon qrgen\assets\app.ico ^
    --add-data "qrgen\assets;qrgen\assets" ^
    app_main.py
if errorlevel 1 goto :fail

echo.
echo Done. The app is at dist\QRGenerator.exe
if /i not "%~1"=="--no-pause" pause
exit /b 0

:fail
echo.
echo Build failed, see the messages above.
if /i not "%~1"=="--no-pause" pause
exit /b 1
