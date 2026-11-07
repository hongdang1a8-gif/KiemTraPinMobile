"""Build KiemTraPin.exe bang PyInstaller (goi tu build_exe.bat)."""

import os
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
os.chdir(HERE)

# Python cai lech (exe va thu vien o 2 noi) -> chi duong dan Tcl/Tk cho PyInstaller
sys.path.insert(0, str(HERE))
import app_gui  # noqa: E402,F401  (goi _ensure_tcl khi import)

import android_core  # noqa: E402
import PyInstaller.__main__  # noqa: E402
import subprocess  # noqa: E402

# Tao lai danh sach dung luong pin hang (data/battery_db.json) tu data/pin_hang/*.csv
subprocess.run([sys.executable, str(HERE / "tools" / "build_battery_db.py")], check=True)

# Dong goi kem adb (Google Platform-Tools) de may dung khong can cai them
adb = android_core.find_adb()
if not adb:
    sys.exit("Không tìm thấy adb.exe. Cài: winget install Google.PlatformTools  (hoặc giải nén vào ./platform-tools)")
pt_dir = HERE / "build" / "platform-tools"
shutil.rmtree(pt_dir, ignore_errors=True)
pt_dir.mkdir(parents=True)
for name in ("adb.exe", "AdbWinApi.dll", "AdbWinUsbApi.dll", "libwinpthread-1.dll", "NOTICE.txt"):
    src = adb.parent / name
    if src.exists():
        shutil.copy2(src, pt_dir / name)
print("Đóng gói adb từ", adb.parent)

PyInstaller.__main__.run([
    "app_gui.py",
    "--name=KiemTraPin",
    "--onefile",
    "--windowed",
    "--noconfirm",
    "--clean",
    f"--icon={HERE / 'icon.ico'}",
    f"--add-data={HERE / 'icon.ico'};.",
    f"--add-data={pt_dir};platform-tools",
    f"--add-data={HERE / 'data' / 'battery_db.json'};data",
    "--distpath=build/dist",
    "--workpath=build/work",
    "--specpath=build",
])

try:
    shutil.copy2(HERE / "build" / "dist" / "KiemTraPin.exe", HERE / "KiemTraPin.exe")
except PermissionError:
    sys.exit("KiemTraPin.exe đang mở nên không ghi đè được. Đóng ứng dụng rồi chạy lại build_exe.bat "
             r"(bản mới đã có sẵn ở build\dist\KiemTraPin.exe).")
print("Da tao", HERE / "KiemTraPin.exe")
