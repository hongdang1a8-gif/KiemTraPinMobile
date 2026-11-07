"""
updater - Cap nhat OTA tu GitHub Releases (repo cong khai, khong can dang nhap).

Moi ban release co 3 file:
  KiemTraPin.exe     ung dung
  battery_db.json    danh sach dung luong pin hang
  SHA256SUMS.txt     ma kiem tra cua 2 file tren

- Danh sach pin: tu cap nhat ngam khi co ban moi hon (ghi vao data/battery_db.json canh exe).
- Ung dung: bao co phien ban moi; nguoi dung bam "Cap nhat" -> tai, kiem tra SHA-256,
  thay file exe sau khi app dong va mo lai.
Chi chay khi la ban .exe (khong ghi de file trong thu muc ma nguon).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path
from typing import Any, Callable, Optional

import pin_core as core
from version import REPO, __version__

API_LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{REPO}/releases/latest"
USER_AGENT = f"KiemTraPin-updater/{__version__}"
DB_FORMAT = 1  # phien ban cau truc battery_db.json ma app nay doc duoc

FROZEN = bool(getattr(sys, "frozen", False))


class UpdateError(Exception):
    pass


def parse_version(v: str) -> tuple[int, ...]:
    nums = re.findall(r"\d+", v or "")
    return tuple(int(n) for n in nums[:3]) or (0,)


def _get(url: str, timeout: float = 15) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/octet-stream, */*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 - chi URL https cua GitHub
        return r.read()


def _download(url: str, dest: Path, progress: Optional[Callable[[int, int], None]] = None) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=30) as r, dest.open("wb") as f:  # noqa: S310
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while chunk := r.read(256 * 1024):
            f.write(chunk)
            done += len(chunk)
            if progress:
                progress(done, total)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ------------------------------------------------------------- release ---
def latest_release() -> dict[str, Any]:
    """{version, tag, notes, url, assets{name: download_url}, sums{name: sha256}}"""
    req = urllib.request.Request(API_LATEST, headers={"User-Agent": USER_AGENT,
                                                      "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:  # noqa: S310
            data = json.loads(r.read().decode("utf-8"))
    except Exception as e:  # noqa: BLE001
        raise UpdateError(f"Không kiểm tra được cập nhật ({e}).") from e
    assets = {a["name"]: a["browser_download_url"] for a in data.get("assets", [])}
    sums: dict[str, str] = {}
    if "SHA256SUMS.txt" in assets:
        for line in _get(assets["SHA256SUMS.txt"]).decode("utf-8", "replace").splitlines():
            m = re.match(r"([0-9a-fA-F]{64})\s+\*?(\S+)", line.strip())
            if m:
                sums[m.group(2)] = m.group(1).lower()
    return {
        "version": data.get("tag_name", "").lstrip("vV"),
        "tag": data.get("tag_name", ""),
        "notes": (data.get("body") or "").strip(),
        "url": data.get("html_url") or RELEASES_PAGE,
        "assets": assets,
        "sums": sums,
    }


def app_update_available(rel: dict[str, Any]) -> bool:
    return parse_version(rel["version"]) > parse_version(__version__) and "KiemTraPin.exe" in rel["assets"]


# ------------------------------------------------------- danh sach pin ---
def local_db_path() -> Path:
    return core.APP_DIR / "data" / "battery_db.json"


def update_battery_db(rel: dict[str, Any]) -> Optional[str]:
    """Tai battery_db.json moi neu khac ban dang dung. Tra ve mo ta thay doi hoac None."""
    if not FROZEN:
        return None
    url, want = rel["assets"].get("battery_db.json"), rel["sums"].get("battery_db.json")
    if not url or not want:
        return None
    import android_core

    current = android_core._db_path()
    if current.is_file() and sha256(current) == want:
        return None  # da la ban moi nhat
    dest = local_db_path()
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".tmp")
    _download(url, tmp)
    if sha256(tmp) != want:
        tmp.unlink(missing_ok=True)
        raise UpdateError("Danh sách pin tải về bị lỗi (sai mã kiểm tra), đã bỏ qua.")
    try:
        new = json.loads(tmp.read_text(encoding="utf-8"))
        if new.get("format", 1) > DB_FORMAT or "models" not in new or "entries" not in new:
            raise ValueError("định dạng mới hơn ứng dụng")
    except ValueError as e:
        tmp.unlink(missing_ok=True)
        raise UpdateError(f"Danh sách pin mới cần phiên bản ứng dụng mới hơn ({e}).") from e
    old_count = len(android_core.battery_db().get("entries", {}))
    os.replace(tmp, dest)
    android_core._DB = None  # nap lai lan doc sau
    return f"Đã cập nhật danh sách pin: {old_count} → {len(new['entries'])} dòng máy (bản {new.get('generated', '?')})."


# ----------------------------------------------------------- ung dung ---
def download_app(rel: dict[str, Any], progress: Optional[Callable[[int, int], None]] = None) -> Path:
    if not FROZEN:
        raise UpdateError("Chỉ cập nhật được khi chạy bản KiemTraPin.exe.")
    want = rel["sums"].get("KiemTraPin.exe")
    if not want:
        raise UpdateError("Bản phát hành thiếu mã kiểm tra SHA-256, không cập nhật tự động.")
    exe = Path(sys.executable).resolve()
    new = exe.with_name(exe.stem + ".new.exe")
    try:
        _download(rel["assets"]["KiemTraPin.exe"], new, progress)
    except PermissionError as e:
        raise UpdateError("Không ghi được vào thư mục chứa ứng dụng. Hãy tải bản mới bằng tay.") from e
    if sha256(new) != want:
        new.unlink(missing_ok=True)
        raise UpdateError("File tải về bị lỗi (sai mã kiểm tra SHA-256), đã huỷ cập nhật.")
    return new


def install_and_restart(new_exe: Path) -> None:
    """Chay script nho: doi app thoat -> thay exe -> mo lai. Goi xong thi app phai thoat ngay."""
    exe = Path(sys.executable).resolve()
    pids = sorted({os.getpid(), os.getppid()})  # ban onefile co 2 tien trinh (bootloader + app)
    sleep = "ping -n 2 127.0.0.1 >nul"  # cho 1 giay (timeout khong chay khi khong co console)
    lines = ["@echo off", "chcp 65001 >nul"]
    for p in pids:
        lines += [f":w{p}", f'tasklist /FI "PID eq {p}" 2>nul | find "{p}" >nul && ({sleep} & goto w{p})']
    lines += [
        "set n=0",
        ":mv",
        f'move /y "{new_exe}" "{exe}" >nul 2>&1 || (set /a n+=1 & {sleep} & if !n! lss 30 goto mv)',
        f'start "" "{exe}"',
        'del "%~f0"',
    ]
    bat = Path(tempfile.gettempdir()) / "KiemTraPin_update.cmd"
    bat.write_text("\r\n".join(lines) + "\r\n", encoding="utf-8")
    subprocess.Popen(
        ["cmd", "/v:on", "/c", str(bat)],  # /v:on: bat bien tre !n! trong vong lap
        creationflags=0x08000000 | 0x00000200,  # CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP
        close_fds=True,
    )
