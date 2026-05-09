@echo off
title EcoLyser Device Monitor
color 0B

echo.
echo  ╔═══════════════════════════════════════╗
echo  ║      EcoLyser Device Monitor          ║
echo  ║      Starting server...               ║
echo  ╚═══════════════════════════════════════╝
echo.

:: Check if Python is installed
python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo  [ERROR] Python not found. Please install Python 3.8+
    echo  Download from: https://www.python.org/downloads/
    pause
    exit /b 1
)

:: Check if required packages are installed
echo  Checking dependencies...
python -c "import flask, pymongo, pandas, openpyxl" >nul 2>&1
if %errorlevel% neq 0 (
    echo  Installing required packages...
    pip install flask pymongo pandas openpyxl
    echo.
)

:: Get local IP for display
for /f "tokens=2 delims=:" %%a in ('ipconfig ^| findstr /r "IPv4"') do (
    set LOCAL_IP=%%a
    goto :found_ip
)
:found_ip
set LOCAL_IP=%LOCAL_IP: =%

echo  ✓ Server starting on port 5000
echo.
echo  ┌─────────────────────────────────────┐
echo  │  Local:    http://127.0.0.1:5000    │
echo  │  Network:  http://%LOCAL_IP%:5000   │
echo  │                                     │
echo  │  Scan QR in the app to open         │
echo  │  on your phone!                     │
echo  └─────────────────────────────────────┘
echo.
echo  Press Ctrl+C to stop the server.
echo.

:: Start Flask (opens browser automatically via app.py)
python app.py

pause
