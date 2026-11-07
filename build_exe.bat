@echo off
rem Dong goi app giao dien thanh 1 file KiemTraPin.exe (khong can cai Python tren may dung).
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Chay DocPin.bat truoc de tao moi truong .venv
    pause
    exit /b 1
)
".venv\Scripts\python.exe" -m pip install -q --disable-pip-version-check pyinstaller pillow
".venv\Scripts\python.exe" make_icon.py
".venv\Scripts\python.exe" build_exe.py
if errorlevel 1 (
    echo BUILD THAT BAI
    pause
    exit /b 1
)
echo.
echo Xong: %~dp0KiemTraPin.exe
pause
