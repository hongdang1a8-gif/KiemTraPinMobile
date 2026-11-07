@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
title DocPinIOS - Kiem tra pin iPhone/iPad

if exist ".venv\Scripts\python.exe" goto run

echo [Lan dau chay] Dang tao moi truong va cai thu vien, vui long cho 1-2 phut...
where py >nul 2>nul
if %errorlevel%==0 (
    py -3 -m venv .venv
) else (
    python -m venv .venv
)
if not exist ".venv\Scripts\python.exe" goto err_py
".venv\Scripts\python.exe" -m pip install -q --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto err_pip
echo Cai dat xong.
echo.

:run
".venv\Scripts\python.exe" doc_pin.py %*
if errorlevel 1 pause
exit /b

:err_py
echo LOI: Khong tim thay Python. Cai Python 3.10+ tu python.org (tick "Add to PATH") roi chay lai.
pause
exit /b 1

:err_pip
echo LOI: Cai thu vien that bai. Kiem tra ket noi mang roi chay lai.
rmdir /s /q .venv
pause
exit /b 1
