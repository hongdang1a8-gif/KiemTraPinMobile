"""
android_core - Doc tinh trang pin dien thoai Android qua ADB (cap USB, bat "Gỡ lỗi USB").

Nguon du lieu (dung cai nao co, vi moi hang mo mot kieu):
  - dumpsys battery        : muc pin, trang thai sac, nhiet do, dien ap, tinh trang (health), Samsung ASOC/BSOH
  - /sys/class/power_supply: cycle_count, charge_full, charge_full_design (bo do pin)
  - dumpsys batterystats   : dung luong thiet ke (power profile) va dung luong "hoc" duoc (learned capacity)
"""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import sys
from pathlib import Path
from typing import Any, Optional

import pin_core as core

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
PLATFORM_TOOLS_URL = "https://developer.android.com/tools/releases/platform-tools"
REFERENCE_CYCLES = 800  # muc tham khao; tuy hang 500-1000+ chu ky

HEALTH_ENUM = {
    1: "Không rõ", 2: "Tốt", 3: "Quá nóng", 4: "Hỏng", 5: "Quá áp", 6: "Lỗi không xác định", 7: "Quá lạnh",
}
STATUS_ENUM = {1: "Không rõ", 2: "Đang sạc", 3: "Đang dùng pin", 4: "Không sạc", 5: "Đã sạc đầy"}

PROPS = [
    "ro.product.manufacturer", "ro.product.brand", "ro.product.model", "ro.product.marketname",
    "ro.product.vendor.marketname", "ro.config.marketing_name", "ro.product.odm.marketname",
    "ro.build.version.release", "ro.build.version.sdk", "ro.serialno",
]
SYSFS_FILES = ["cycle_count", "battery_cycle", "charge_full", "charge_full_design", "current_now", "capacity"]

# 1 lan goi adb shell, cac phan ngan cach bang ##TEN
SHELL_SCRIPT = (
    "echo '##PROPS'; for p in " + " ".join(PROPS) + "; do echo \"$p=$(getprop $p)\"; done; "
    "echo \"device_name=$(settings get global device_name 2>/dev/null)\"; "
    "echo '##BATTERY'; dumpsys battery 2>/dev/null; "
    "echo '##SYSFS'; for d in battery bms; do for f in " + " ".join(SYSFS_FILES) + "; do "
    "v=$(cat /sys/class/power_supply/$d/$f 2>/dev/null) && echo \"$d/$f=$v\"; done; done; "
    "echo '##STATS'; dumpsys batterystats 2>/dev/null | grep -iE 'battery capacity|learned' | head -n 12; "
    "echo '##END'"
)


# -------------------------------------------------------------------- adb --
def find_adb() -> Optional[Path]:
    bundle = Path(getattr(sys, "_MEIPASS", core.APP_DIR))
    candidates = [bundle / "platform-tools" / "adb.exe", core.APP_DIR / "platform-tools" / "adb.exe"]
    which = shutil.which("adb")
    if which:
        candidates.append(Path(which))
    winget = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Packages"
    if winget.is_dir():
        candidates += sorted(winget.glob("Google.PlatformTools*/platform-tools/adb.exe"))
    sdk = Path(os.environ.get("LOCALAPPDATA", "")) / "Android" / "Sdk" / "platform-tools" / "adb.exe"
    candidates.append(sdk)
    return next((p for p in candidates if p.is_file()), None)


class Adb:
    def __init__(self, path: Path) -> None:
        self.path = str(path)
        self.started_server = False

    def run(self, *args: str, timeout: float = 20) -> str:
        r = subprocess.run(
            [self.path, *args], capture_output=True, timeout=timeout, creationflags=CREATE_NO_WINDOW,
        )
        out = r.stdout.decode("utf-8", "replace")
        if r.returncode != 0:
            err = r.stderr.decode("utf-8", "replace").strip()
            raise RuntimeError(err or out.strip() or f"adb lỗi {r.returncode}")
        return out

    @staticmethod
    def _server_running() -> bool:
        try:
            socket.create_connection(("127.0.0.1", 5037), timeout=0.3).close()
            return True
        except OSError:
            return False

    def ensure_server(self) -> None:
        if not self._server_running():
            self.run("start-server", timeout=30)
            self.started_server = True  # chi tat server do minh bat

    def devices(self) -> list[dict[str, str]]:
        """[{serial, state, model}] - state: device | unauthorized | offline | ..."""
        self.ensure_server()
        res = []
        for line in self.run("devices", "-l", timeout=10).splitlines()[1:]:
            parts = line.split()
            if len(parts) < 2 or parts[0].startswith("emulator-"):
                continue
            extra = dict(p.split(":", 1) for p in parts[2:] if ":" in p)
            res.append({"serial": parts[0], "state": parts[1], "model": extra.get("model", "").replace("_", " ")})
        return res

    def shutdown(self) -> None:
        if self.started_server:
            try:
                self.run("kill-server", timeout=5)
            except Exception:  # noqa: BLE001
                pass

    def read_device(self, serial: str) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
        """Tra ve (info, raw, analysis) giong pin_core.read_device."""
        out = self.run("-s", serial, "shell", SHELL_SCRIPT, timeout=60)
        raw = parse_output(out)
        info = device_info(raw, serial)
        return info, raw, analyze(raw)


# ------------------------------------- dien thoai cam nhung chua bat ADB --
# Ma hang USB (VID) cua cac hang dien thoai. STRONG: chi dung cho dien thoai -> chac chan.
PHONE_VIDS = {
    "2717": "Xiaomi", "22D9": "OPPO / realme", "2D95": "vivo", "2A70": "OnePlus", "18D1": "Google",
    "339B": "Honor", "12D1": "Huawei", "2E04": "Nokia", "22B8": "Motorola", "04E8": "Samsung",
    "0FCE": "Sony", "1004": "LG", "0E8D": "Android (MediaTek)", "1782": "Android (Unisoc)",
    "05C6": "Android (Qualcomm)", "17EF": "Lenovo", "0B05": "ASUS", "19D2": "ZTE", "0BB4": "HTC",
}
STRONG_VIDS = {"2717", "22D9", "2D95", "2A70", "18D1", "339B", "12D1", "2E04", "22B8"}
SKIP_CLASSES = {"bluetooth", "net", "hidclass", "camera", "biometric", "media", "audioendpoint", "diskdrive",
                "printer", "monitor", "keyboard", "mouse", "scsiadapter", "ports", "modem", "volume"}
PHONE_WORDS = re.compile(r"android|adb|mtp|galaxy|mobile|phone|redmi|xiaomi|oppo|vivo|pixel|realme", re.I)

_PS_PNP = (
    "Get-CimInstance Win32_PnPEntity -Filter \"PNPDeviceID LIKE 'USB\\\\VID_%'\" | "
    "Select-Object Name,PNPClass,PNPDeviceID | ConvertTo-Json -Compress"
)


def detect_usb_phones(adb_serials: set[str]) -> list[dict[str, str]]:
    """Dien thoai Android dang cam USB ma ADB khong thay (chua bat Go loi USB). Chi chay tren Windows."""
    if os.name != "nt":
        return []
    import base64
    enc = base64.b64encode(_PS_PNP.encode("utf-16-le")).decode()
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", enc],
            capture_output=True, timeout=20, creationflags=CREATE_NO_WINDOW,
        )
        data = json.loads(r.stdout.decode("utf-8", "replace") or "[]")
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return []
    if isinstance(data, dict):
        data = [data]

    groups: dict[str, dict[str, Any]] = {}
    for e in data:
        m = re.match(r"USB\\VID_([0-9A-F]{4})&PID_([0-9A-F]{4})(&MI_\w+)?\\(.+)", e.get("PNPDeviceID") or "", re.I)
        if not m or m.group(1).upper() not in PHONE_VIDS:
            continue
        vid, pid = m.group(1).upper(), m.group(2).upper()
        g = groups.setdefault(f"{vid}{pid}", {"vid": vid, "serial": "", "classes": set(), "names": []})
        if not m.group(3):
            g["serial"] = m.group(4)  # thiet bi cha: phan cuoi la so serial USB (= serial cua adb)
        g["classes"].add((e.get("PNPClass") or "").lower())
        g["names"].append((e.get("PNPClass") or "", e.get("Name") or ""))

    adb_lower = {s.lower() for s in adb_serials}
    phones = []
    for key, g in groups.items():
        if g["serial"].lower() in adb_lower:
            continue  # ADB da thay may nay
        if g["classes"] & SKIP_CLASSES and not g["classes"] & {"wpd", "androidusbdeviceclass"}:
            continue
        names = " ".join(n for _, n in g["names"])
        is_phone = (
            g["classes"] & {"wpd", "androidusbdeviceclass", "image"}
            or PHONE_WORDS.search(names)
            or g["vid"] in STRONG_VIDS
        )
        if not is_phone:
            continue
        # Ten dep nhat: ten thiet bi di dong (WPD) thuong la ten may, vd "Redmi 10C", "Galaxy A15"
        wpd = next((n for c, n in g["names"] if c.lower() == "wpd" and n), "")
        brand = PHONE_VIDS[g["vid"]]
        phones.append({"key": f"{key}_{g['serial']}", "name": wpd or f"Điện thoại {brand}",
                       "brand": brand, "serial": g["serial"]})
    return phones


# ---------------------------------------------------------------- parsing --
def parse_output(out: str) -> dict[str, Any]:
    sections: dict[str, list[str]] = {}
    cur = None
    for line in out.replace("\r", "").splitlines():
        m = re.fullmatch(r"##(\w+)", line.strip())
        if m:
            cur = m.group(1)
            sections[cur] = []
        elif cur:
            sections[cur].append(line)

    props = dict(l.split("=", 1) for l in sections.get("PROPS", []) if "=" in l)
    sysfs = dict(l.split("=", 1) for l in sections.get("SYSFS", []) if "=" in l)
    battery: dict[str, str] = {}
    for l in sections.get("BATTERY", []):
        if ":" in l:
            k, v = l.split(":", 1)
            battery.setdefault(k.strip().lower(), v.strip())
    stats: dict[str, int] = {}
    for l in sections.get("STATS", []):
        m = re.search(r"([A-Za-z ]*(?:battery capacity|learned battery capacity))\s*:\s*(\d+)", l, re.I)
        if m:
            stats.setdefault(m.group(1).strip().lower(), int(m.group(2)))
    return {"props": props, "battery": battery, "sysfs": sysfs, "batterystats": stats}


def _int(v: Any) -> Optional[int]:
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return None


def _mah(v: Any) -> Optional[int]:
    """sysfs charge_* thuong la uAh; mot so may bao mAh."""
    n = _int(v)
    if not n or n <= 0:
        return None
    return round(n / 1000) if n > 100_000 else n


def device_info(raw: dict[str, Any], serial: str) -> dict[str, Any]:
    p = raw["props"]
    brand = (p.get("ro.product.manufacturer") or p.get("ro.product.brand") or "").strip()
    model_code = (p.get("ro.product.model") or "").strip()
    market = next(
        (p.get(k, "").strip() for k in ("ro.product.marketname", "ro.product.vendor.marketname",
                                        "ro.config.marketing_name", "ro.product.odm.marketname")
         if p.get(k, "").strip()),
        "",
    )
    model = market or model_code or "?"
    if brand and not model.lower().startswith(brand.lower()):
        model = f"{brand.capitalize()} {model}"
    if market and model_code and model_code not in model:
        model += f" ({model_code})"
    name = (p.get("device_name") or "").strip()
    if not name or name == "null":
        name = market or model_code or "Android"
    release = p.get("ro.build.version.release", "?")
    return {
        "platform": "android",
        "name": name,
        "model": model,
        "product_type": model_code or "?",
        "ios": release,
        "os": f"Android {release}",
        "serial": p.get("ro.serialno") or serial,
        "udid": serial,
    }


# ------------------------------------------ danh sach dung luong hang --
_DB: Optional[dict[str, Any]] = None


def _db_path() -> Path:
    """Uu tien file data/battery_db.json canh exe (de cap nhat danh sach khong can build lai)."""
    local = core.APP_DIR / "data" / "battery_db.json"
    if local.is_file():
        return local
    return Path(getattr(sys, "_MEIPASS", core.APP_DIR)) / "data" / "battery_db.json"


def battery_db() -> dict[str, Any]:
    global _DB
    if _DB is None:
        try:
            _DB = json.loads(_db_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _DB = {"entries": {}, "models": {}}
    return _DB


def _norm(name: str) -> str:
    return re.sub(r"\s+", " ", name.strip().lower())


def lookup_capacity(props: dict[str, str]) -> Optional[dict[str, Any]]:
    """Tra dung luong hang cong bo theo ma may (ro.product.model), du phong theo ten thuong mai."""
    db = battery_db()
    code = (props.get("ro.product.model") or "").strip().upper()
    key = db["models"].get(code)
    if key is None:
        for k in ("ro.product.marketname", "ro.product.vendor.marketname", "ro.config.marketing_name",
                  "ro.product.odm.marketname"):
            name = _norm(props.get(k) or "")
            if name and name in db["entries"]:
                key = name
                break
    return db["entries"].get(key) if key else None


def source_domain(url: str) -> str:
    m = re.match(r"https?://(?:www\.)?([^/]+)", url or "")
    return m.group(1) if m else ""


# --------------------------------------------------------------- analysis --
def analyze(raw: dict[str, Any]) -> dict[str, Any]:
    b, sysfs, st = raw["battery"], raw["sysfs"], raw["batterystats"]
    props = raw.get("props") or {}

    def sys_val(name: str) -> Optional[str]:
        return sysfs.get(f"battery/{name}") or sysfs.get(f"bms/{name}")

    level_v, scale = _int(b.get("level")), _int(b.get("scale")) or 100
    soc = round(level_v * 100 / scale) if level_v is not None else None

    # --- dung luong thiet ke: CHI lay tu danh sach hang cong bo (so may tu khai bao hay sai)
    spec = lookup_capacity(props)
    design = spec["mah"] if spec else None
    design_src = "db" if spec else None
    profile_design = st.get("estimated battery capacity") or _mah(sys_val("charge_full_design"))

    # --- dung luong day hien tai: bo do pin > Android hoc duoc > uoc tinh tu bo dem sac
    cc = _int(b.get("charge counter"))
    cc_full = round(cc / 1000 / (soc / 100)) if cc and cc > 0 and soc and soc >= 20 else None
    if cc_full and not (500 <= cc_full <= 30000):
        cc_full = None  # don vi la / so lieu sai
    sys_full = _mah(sys_val("charge_full"))
    learned = st.get("last learned battery capacity")
    if sys_full:
        full, full_src = sys_full, "Bộ đo pin (charge_full)"
    elif learned:
        full, full_src = learned, "Thống kê Android (dung lượng học được)"
    elif cc_full:
        full, full_src = cc_full, "Ước tính từ bộ đếm sạc"
    else:
        full, full_src = None, None

    health: Optional[float] = None
    source = None
    vendor_soh = next(
        (_int(b[k]) for k in ("msavedbatterybsoh", "msavedbatteryasoc", "battery soh", "state of health")
         if k in b and _int(b[k]) and 0 < _int(b[k]) <= 100),
        None,
    )
    if design and full:
        ratio = full / design * 100
        if 30 <= ratio <= 150:  # loai so lieu sai don vi
            health = round(ratio, 1)
            source = f"{full_src} ÷ dung lượng hãng công bố"

    cycles = first_pos(
        _int(sys_val("cycle_count")),
        _int(sys_val("battery_cycle")),
        next((_int(v) for k, v in b.items() if "cycle" in k and _int(v)), None),
    )

    # --- trang thai sac
    plugged = [n for n, k in (("Sạc AC", "ac powered"), ("USB", "usb powered"),
                              ("Không dây", "wireless powered"), ("Dock", "dock powered"))
               if b.get(k, "").lower() == "true"]
    status = _int(b.get("status"))
    mcc, mcv = _int(b.get("max charging current")), _int(b.get("max charging voltage"))
    watts = round(mcc * mcv / 1e12) if mcc and mcv and mcc > 0 and mcv > 0 else None
    cur = _int(sys_val("current_now"))
    amperage = None
    if cur:
        amperage = abs(round(cur / 1000)) if abs(cur) > 20_000 else abs(cur)
    temp = _int(b.get("temperature"))
    temp_c = round(temp / 10, 1) if temp is not None else None
    hcode = _int(b.get("health"))

    # --- danh gia
    warnings: list[str] = []
    level = 0
    not_in_db = spec is None
    if not_in_db:
        code = props.get("ro.product.model", "?")
        warnings.append(
            f"Mẫu máy này (mã {code}) chưa có trong danh sách dung lượng pin của hãng, nên chưa tính được "
            "sức khoẻ pin. Gửi mã máy này để bổ sung vào danh sách."
        )
    elif not full:
        warnings.append("Máy không cho đọc dung lượng đầy hiện tại, nên chưa tính được sức khoẻ pin.")
    suspicious = health is not None and health > 105
    if suspicious:
        warnings.append(f"Dung lượng báo cáo ({full} mAh) lớn hơn thiết kế ({design} mAh): số liệu không đáng tin.")
        level = 1
    elif health is not None:
        if health < 80:
            warnings.append(f"Dung lượng tối đa chỉ còn ~{health:g}% (dưới 80%).")
            level = 2
        elif health < 85:
            warnings.append(f"Dung lượng tối đa ~{health:g}%, sắp xuống dưới 80%.")
            level = max(level, 1)
    if cycles and cycles > REFERENCE_CYCLES:
        warnings.append(f"Đã sạc {cycles} chu kỳ, vượt mức tham khảo {REFERENCE_CYCLES} (tuỳ hãng 500–1000+).")
        level = max(level, 1)
    if hcode in (3, 5, 6, 7):
        warnings.append(f"Android báo tình trạng pin: {HEALTH_ENUM[hcode]}.")
        level = max(level, 1)
    elif hcode == 4:
        warnings.append("Android báo pin HỎNG (dead).")
        level = 2
    if temp_c is not None and temp_c >= 40:
        warnings.append(f"Pin đang nóng ({temp_c} °C), máy sẽ giảm hoặc ngừng sạc.")
        level = max(level, 1)
    if health is None and level == 0:
        level = 3  # khong co so lieu suc khoe -> khong ket luan "TOT"

    return {
        "platform": "android",
        "design": design,
        "design_source": design_src,
        "design_spec": spec,           # {name, mah, source_type, source_url, ...} hoac None
        "not_in_db": not_in_db,
        "profile_design": profile_design,  # so may tu khai bao - chi de tham khao, khong dung tinh %
        "vendor_soh": vendor_soh,
        "nominal": full,
        "full_source": full_src,
        "cc_full": cc_full,
        "health": health,
        "health_source": source,
        "capacity_suspicious": suspicious,
        "fcc_min": None,
        "fcc_max": None,
        "cycles": cycles,
        "rated": REFERENCE_CYCLES,
        "rated_label": "tham khảo",
        "soc": soc,
        "voltage": _int(b.get("voltage")),
        "temp_c": temp_c,
        "daily_min": None,
        "daily_max": None,
        "battery_serial": None,
        "android_health": HEALTH_ENUM.get(hcode) if hcode else None,
        "technology": b.get("technology"),
        "external": bool(plugged),
        "is_charging": status == 2,
        "fully_charged": status == 5,
        "amperage": amperage,
        "not_charging_reason": None,
        "adapter_desc": " + ".join(plugged) if plugged else None,
        "adapter_watts": watts,
        "adapter_mv": round(mcv / 1000) if mcv and mcv > 0 else None,
        "adapter_ma": round(mcc / 1000) if mcc and mcc > 0 else None,
        "vac": None,
        "max_pack": None,
        "voltage_capped": False,
        "warnings": warnings,
        "level": level,
    }


def first_pos(*vals: Optional[int]) -> Optional[int]:
    return next((v for v in vals if v and v > 0), None)
