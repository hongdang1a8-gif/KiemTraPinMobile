"""
DocPinIOS (ban dong lenh) - Doc tinh trang pin iPhone / iPad dang cam qua USB.

    .venv\\Scripts\\python.exe doc_pin.py          # kiem tra nhieu may lien tiep
    .venv\\Scripts\\python.exe doc_pin.py --once   # kiem tra 1 lan roi thoat

Ban giao dien: app_gui.py / KiemTraPin.exe
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys

import android_core
import pin_core as core

os.system("")  # bat ANSI color tren Windows console
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

RED, YEL, DIM, RST = "\033[91m", "\033[93m", "\033[2m", "\033[0m"


def run_android() -> int:
    """Doc cac may Android dang cam (qua adb). Tra ve so may tim thay."""
    path = android_core.find_adb()
    if not path:
        return 0
    adb = android_core.Adb(path)
    try:
        devices = adb.devices()
        for d in devices:
            if d["state"] != "device":
                msg = "bấm “Cho phép gỡ lỗi USB” trên điện thoại" if d["state"] == "unauthorized" else d["state"]
                print(f"{YEL}   Android {d['serial']}: {msg}, rồi chạy lại.{RST}\n")
                continue
            try:
                info, raw, a = adb.read_device(d["serial"])
                print(core.build_report(info, a, color=True))
                path_txt = core.save_report(info, core.build_report(info, a), raw)
                print(f"{DIM}   Đã lưu báo cáo: {path_txt}{RST}\n")
            except Exception as e:  # noqa: BLE001
                print(f"{RED}   Lỗi khi đọc Android {d['serial']}: {e}{RST}\n")
        return len(devices)
    finally:
        adb.shutdown()


async def run_once(wait_seconds: int = 60) -> None:
    if run_android():
        # da co may Android: chi doc them iPhone neu dang cam, khong cho / khong bao loi
        try:
            for s in await core.list_usb_serials():
                await read_ios(s)
        except core.AppleServiceMissing:
            pass
        return
    try:
        serials = await core.list_usb_serials()
        if not serials:
            print(f"{YEL}Chưa thấy iPhone/iPad nào cắm USB. Đang chờ tối đa {wait_seconds}s...{RST}")
            for _ in range(wait_seconds // 2):
                await asyncio.sleep(2)
                serials = await core.list_usb_serials()
                if serials:
                    break
    except core.AppleServiceMissing as e:
        print(f"{RED}Không kết nối được Apple Mobile Device Service ({e}).{RST}")
        print(f"Hãy cài iTunes hoặc ứng dụng 'Apple Devices': {core.APPLE_DEVICES_URL}")
        return

    if not serials:
        print(f"{RED}Không tìm thấy thiết bị. Kiểm tra cáp, mở khoá máy và bấm 'Tin cậy'.{RST}")
        return

    print(f"Tìm thấy {len(serials)} thiết bị.\n")
    for s in serials:
        await read_ios(s)


async def read_ios(serial: str) -> None:
    try:
        info, raw, a = await core.read_device(serial, on_status=lambda m: print(f"{YEL}   -> {m}{RST}"))
        print(core.build_report(info, a, color=True))
        path = core.save_report(info, core.build_report(info, a), raw)
        print(f"{DIM}   Đã lưu báo cáo: {path}{RST}")
    except Exception as e:  # noqa: BLE001 - bao loi than thien cho nguoi dung
        print(f"{RED}   Lỗi khi đọc thiết bị {serial}: {e}{RST}")
    print()


def main() -> None:
    parser = argparse.ArgumentParser(description="Đọc tình trạng pin iPhone/iPad qua USB")
    parser.add_argument("--once", action="store_true", help="Kiểm tra 1 lần rồi thoát")
    args = parser.parse_args()

    print("\033[1m\033[96m=== DocPinIOS - Kiểm tra pin iPhone / iPad ===\033[0m\n")
    while True:
        asyncio.run(run_once())
        if args.once:
            return
        try:
            ans = input("Nhấn Enter để kiểm tra lại (cắm máy khác), gõ q rồi Enter để thoát: ")
        except (EOFError, KeyboardInterrupt):
            return
        if ans.strip().lower() in ("q", "quit", "exit", "thoat"):
            return
        print()


if __name__ == "__main__":
    main()
