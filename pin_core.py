"""
pin_core - Phan loi dung chung: doc du lieu pin iPhone/iPad qua USB, phan tich, luu bao cao.
Dung boi doc_pin.py (dong lenh) va app_gui.py (giao dien).
"""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import re
import sys
from pathlib import Path
from typing import Any, Callable, Optional

from pymobiledevice3 import exceptions as pmd_exc
from pymobiledevice3.lockdown import create_using_usbmux
from pymobiledevice3.services.diagnostics import DiagnosticsService
from pymobiledevice3.usbmux import list_devices

if getattr(sys, "frozen", False):  # chay tu file .exe (PyInstaller)
    APP_DIR = Path(sys.executable).resolve().parent
else:
    APP_DIR = Path(__file__).resolve().parent
REPORT_DIR = APP_DIR / "reports"

LEVEL_TEXT = ["TỐT", "CẦN THEO DÕI", "NÊN THAY PIN", "CHƯA ĐỦ DỮ LIỆU"]

APPLE_DEVICES_URL = "https://apps.microsoft.com/detail/9NP83LWLPZ9K"


class AppleServiceMissing(Exception):
    """Khong ket noi duoc Apple Mobile Device Service (chua cai iTunes / Apple Devices)."""


# --------------------------------------------------------------- analysis --
def rated_cycles(product_type: str) -> int:
    """So chu ky Apple cong bo pin con >=80% dung luong.

    iPhone 15 tro len va iPad: 1000 chu ky. iPhone doi cu hon: 500 chu ky.
    """
    m = re.match(r"(iPhone|iPad)(\d+),(\d+)", product_type or "")
    if not m:
        return 500
    family, major, minor = m.group(1), int(m.group(2)), int(m.group(3))
    if family == "iPad":
        return 1000
    if major >= 16 or (major == 15 and minor >= 4):  # iPhone15,4 = iPhone 15
        return 1000
    return 500


def first(*vals: Any) -> Any:
    for v in vals:
        if v not in (None, 0, ""):
            return v
    return None


def analyze(raw: dict[str, Any], product_type: str) -> dict[str, Any]:
    """Rut gon du lieu IORegistry thanh cac chi so + danh gia.

    Ten truong khac nhau giua cac doi iOS (vd. iOS 26+ chuyen dung luong vao BatteryData,
    an nhiet do), nen moi chi so deu doc tu nhieu nguon va co the la None.
    """
    bd = raw.get("BatteryData") or {}
    life = bd.get("LifetimeData") or {}
    charger = raw.get("ChargerData") or {}
    adapter = raw.get("AdapterDetails") or {}

    design = first(raw.get("DesignCapacity"), bd.get("DesignCapacity"))
    nominal = first(
        raw.get("NominalChargeCapacity"),
        bd.get("NominalChargeCapacity"),
        raw.get("AppleRawMaxCapacity"),
        bd.get("FullChargeCapacity"),
    )
    health = round(nominal / design * 100, 1) if design and nominal else None
    cycles = first(raw.get("CycleCount"), bd.get("CycleCount"))
    rated = rated_cycles(product_type)

    vac = charger.get("VacVoltageLimit")
    max_pack = life.get("MaximumPackVoltage")
    voltage_capped = bool(vac and max_pack and max_pack - vac >= 50)

    temp = first(raw.get("Temperature"), raw.get("VirtualTemperature"))
    temp_c = round(temp / 100, 1) if isinstance(temp, (int, float)) else None

    warnings: list[str] = []
    level = 0  # 0 = tot, 1 = theo doi, 2 = nen thay

    capacity_suspicious = health is not None and health > 105
    if capacity_suspicious:
        warnings.append(
            f"Dung lượng báo cáo bất thường ({nominal} mAh > thiết kế {design} mAh): "
            "thường gặp ở pin thay thế không chính hãng, % sức khoẻ pin không đáng tin."
        )
        level = max(level, 1)
    elif health is not None:
        if health < 80:
            warnings.append(f"Dung lượng tối đa chỉ còn ~{health:g}% (dưới 80%).")
            level = 2
        elif health < 85:
            warnings.append(f"Dung lượng tối đa ~{health:g}%, sắp xuống dưới 80%.")
            level = max(level, 1)

    if cycles:
        if cycles > rated:
            warnings.append(f"Đã sạc {cycles} chu kỳ, vượt mức thiết kế {rated} chu kỳ.")
            level = 2
        elif cycles >= rated * 0.8:
            warnings.append(f"Đã sạc {cycles} chu kỳ, gần mức thiết kế {rated} chu kỳ.")
            level = max(level, 1)

    if voltage_capped:
        warnings.append(
            f"iOS đã hạ trần điện áp sạc xuống {vac / 1000:.3f} V (pin từng sạc tới "
            f"{max_pack / 1000:.3f} V): pin lão hoá nên không nạp đầy được."
        )
        level = max(level, 1)

    if temp_c is not None and temp_c >= 40:
        warnings.append(f"Pin đang nóng ({temp_c} °C), iOS sẽ giảm hoặc ngừng sạc.")
        level = max(level, 1)

    daily_min = bd.get("DailyMinSoc")
    if isinstance(daily_min, int) and daily_min <= 10:
        warnings.append(f"Trong ngày pin từng xuống {daily_min}%: xả sâu thường xuyên làm pin nhanh chai.")

    return {
        "platform": "ios",
        "design": design,
        "nominal": nominal,
        "health": health,
        "health_source": None,
        "rated_label": "thiết kế",
        "capacity_suspicious": capacity_suspicious,
        "fcc_min": life.get("MinimumFCC"),
        "fcc_max": life.get("MaximumFCC"),
        "cycles": cycles,
        "rated": rated,
        "soc": raw.get("CurrentCapacity"),
        "voltage": raw.get("Voltage"),
        "temp_c": temp_c,
        "daily_min": daily_min,
        "daily_max": bd.get("DailyMaxSoc"),
        "battery_serial": first(raw.get("Serial"), bd.get("Serial")),
        "external": raw.get("ExternalConnected"),
        "is_charging": raw.get("IsCharging"),
        "fully_charged": raw.get("FullyCharged"),
        "amperage": raw.get("InstantAmperage", raw.get("Amperage")),
        "not_charging_reason": charger.get("NotChargingReason"),
        "adapter_desc": adapter.get("Description"),
        "adapter_watts": adapter.get("Watts"),
        "adapter_mv": adapter.get("AdapterVoltage"),
        "adapter_ma": adapter.get("Current"),
        "vac": vac,
        "max_pack": max_pack,
        "voltage_capped": voltage_capped,
        "warnings": warnings,
        "level": level,
    }


def charge_source_text(a: dict[str, Any]) -> str:
    if not a["external"]:
        return "Không cắm sạc"
    src = a["adapter_desc"] or "không rõ"
    if a["adapter_mv"] and a["adapter_ma"]:
        src += f", {a['adapter_mv'] / 1000:.1f}V × {a['adapter_ma'] / 1000:.2f}A"
    if a["adapter_watts"]:
        src += f" ≈ {a['adapter_watts']}W"
    return src


def charge_state_text(a: dict[str, Any]) -> str:
    if not a["external"]:
        return f"Đang dùng pin, tiêu thụ {abs(a['amperage'])} mA" if a["amperage"] is not None else "Đang dùng pin"
    if a["fully_charged"]:
        return "Đã sạc đầy"
    if a["is_charging"]:
        return f"Đang sạc, dòng vào pin {a['amperage']} mA" if a["amperage"] is not None else "Đang sạc"
    reason = a["not_charging_reason"]
    return f"Không sạc (mã lý do {reason})" if reason else "Không sạc"


# ----------------------------------------------------------------- report --
_ANSI = dict(RED="\033[91m", YEL="\033[93m", GRN="\033[92m", CYN="\033[96m", BLD="\033[1m", DIM="\033[2m", RST="\033[0m")
_PLAIN = {k: "" for k in _ANSI}


def build_report(info: dict[str, Any], a: dict[str, Any], color: bool = False) -> str:
    c = _ANSI if color else _PLAIN
    line = "=" * 66
    sep = "-" * 66
    verdict_color = [c["GRN"], c["YEL"], c["RED"], c["DIM"]][a["level"]]

    def row(label: str, value: Any) -> str:
        return f"   {label:<30}: {value}"

    out = [
        line,
        f" {c['BLD']}{info['name']}{c['RST']}  —  {info['model']}"
        + ("" if info["product_type"] in info["model"] else f" ({info['product_type']})")
        + f"  —  {os_text(info)}",
        f" {c['DIM']}Serial máy: {info['serial']}"
        + (f"   Serial pin: {a['battery_serial']}" if a.get("battery_serial") else "") + c["RST"],
        sep,
        f" ĐÁNH GIÁ: {verdict_color}{c['BLD']}{LEVEL_TEXT[a['level']]}{c['RST']}",
    ]
    out += [f"   - {w}" for w in a["warnings"]] or ["   - Không phát hiện vấn đề."]

    out += [sep, f" {c['CYN']}PIN{c['RST']}"]
    spec = a.get("design_spec")
    if spec:
        out.append(row("Dung lượng hãng công bố", f"{spec['mah']} mAh ({spec['name']})"))
        out.append(row("Nguồn số liệu hãng", spec["source_url"]))
    elif a.get("platform") == "android":
        out.append(row("Dung lượng hãng công bố", f"Chưa có trong danh sách (mã máy {info['product_type']})"))
    else:
        out.append(row("Dung lượng thiết kế", f"{a['design']} mAh" if a["design"] else "?"))
    if a.get("profile_design"):
        out.append(row("Máy tự khai báo (tham khảo)", f"{a['profile_design']} mAh — không dùng để tính"))
    if a.get("vendor_soh"):
        out.append(row("Chỉ số SOH máy tự báo", f"{a['vendor_soh']}%"))
    if a["nominal"]:
        cap = f"{a['nominal']} mAh" + (f" (~{a['health']:g}%)" if a["health"] is not None else "")
        if a.get("full_source"):
            cap += f" — {a['full_source']}"
        if a["capacity_suspicious"]:
            cap += f"  {c['YEL']}[!] bất thường{c['RST']}"
        out.append(row("Dung lượng tối đa hiện tại", cap))
    if a.get("cc_full") and a.get("full_source") != "Ước tính từ bộ đếm sạc":
        out.append(row("Kiểm tra chéo (bộ đếm sạc)", f"~{a['cc_full']} mAh"))
    if a["fcc_min"] and a["fcc_max"]:
        out.append(row("Dung lượng ghi nhận (min–max)", f"{a['fcc_min']} – {a['fcc_max']} mAh"))
    if a.get("health_source"):
        out.append(row("Nguồn số liệu sức khoẻ", a["health_source"]))
    out.append(row("Số chu kỳ sạc", f"{a['cycles']}  ({a.get('rated_label', 'thiết kế')} {a['rated']})"
                   if a["cycles"] else "Không có dữ liệu"))
    out.append(row("Mức pin hiện tại", f"{a['soc']}%"))
    if a["voltage"]:
        out.append(row("Điện áp pin", f"{a['voltage'] / 1000:.3f} V"))
    if a["temp_c"] is not None:
        out.append(row("Nhiệt độ", f"{a['temp_c']} °C"))
    if a["daily_min"] is not None:
        out.append(row("Pin thấp / cao nhất trong ngày", f"{a['daily_min']}% / {a['daily_max']}%"))
    if a.get("android_health"):
        out.append(row("Tình trạng (Android báo)", a["android_health"]))

    out += [sep, f" {c['CYN']}SẠC{c['RST']}"]
    out.append(row("Nguồn sạc", charge_source_text(a)))
    out.append(row("Trạng thái", charge_state_text(a)))
    if a["vac"]:
        cap = f"{a['vac'] / 1000:.3f} V"
        if a["max_pack"]:
            cap += f"  (pin từng sạc tới {a['max_pack'] / 1000:.3f} V)"
        out.append(row("Trần điện áp sạc", cap))
    out.append(line)
    return "\n".join(out)


def os_text(info: dict[str, Any]) -> str:
    return info.get("os") or f"iOS {info.get('ios', '?')}"


def _json_default(o: Any) -> Any:
    if isinstance(o, (bytes, bytearray)):
        return o.hex()
    if isinstance(o, (dt.datetime, dt.date)):
        return o.isoformat()
    return str(o)


def save_report(info: dict[str, Any], text: str, raw: dict[str, Any]) -> Path:
    """Luu <thoi gian>_<ten may>.txt va .json vao REPORT_DIR, tra ve duong dan file .txt."""
    REPORT_DIR.mkdir(exist_ok=True)
    now = dt.datetime.now()
    safe = re.sub(r'[\\/:*?"<>|\s]+', "_", info["name"]).strip("_.") or "device"
    base = f"{now:%Y%m%d_%H%M%S}_{safe}"
    txt = REPORT_DIR / f"{base}.txt"
    txt.write_text(f"Thời điểm kiểm tra: {now:%d/%m/%Y %H:%M:%S}\n{text}\n", encoding="utf-8")
    (REPORT_DIR / f"{base}.json").write_text(
        json.dumps({"device": info, "battery_raw": raw}, ensure_ascii=False, indent=2, default=_json_default),
        encoding="utf-8",
    )
    return txt


# ----------------------------------------------------------------- device --
async def list_usb_serials() -> list[str]:
    try:
        devices = await list_devices()
    except (pmd_exc.ConnectionFailedToUsbmuxdError, ConnectionRefusedError, OSError) as e:
        raise AppleServiceMissing(str(e)) from e
    serials: list[str] = []
    for d in devices:
        if d.connection_type == "USB" and d.serial not in serials:
            serials.append(d.serial)
    return serials


async def _connect_lockdown(serial: str, on_status: Callable[[str], None], attempts: int):
    """Ket noi lockdown; cho nguoi dung bam 'Tin cay' / mo khoa neu can."""
    told: Optional[str] = None
    for _ in range(attempts):
        try:
            return await create_using_usbmux(serial=serial)
        except pmd_exc.PairingDialogResponsePendingError:
            msg = "Mở khoá máy và bấm 'Tin cậy' (Trust) trên màn hình, rồi nhập mật mã nếu được hỏi."
        except pmd_exc.PasswordRequiredError:
            msg = "Hãy mở khoá màn hình thiết bị để tiếp tục."
        except getattr(pmd_exc, "UserDeniedPairingError", ()) as e:  # type: ignore[misc]
            raise RuntimeError("Đã bấm 'Không tin cậy'. Rút cáp ra cắm lại rồi bấm 'Tin cậy'.") from e
        if msg != told:
            on_status(msg)
            told = msg
        await asyncio.sleep(3)
    raise RuntimeError("Hết thời gian chờ. Mở khoá máy, bấm 'Tin cậy' rồi kiểm tra lại.")


async def read_device(
    serial: str,
    on_status: Callable[[str], None] = lambda _m: None,
    attempts: int = 20,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Doc 1 thiet bi. Tra ve (info, raw, analysis)."""
    lockdown = await _connect_lockdown(serial, on_status, attempts)
    try:
        v = lockdown.all_values
        product_type = v.get("ProductType") or "?"
        info = {
            "platform": "ios",
            "name": v.get("DeviceName") or "?",
            "model": lockdown.display_name or product_type,
            "product_type": product_type,
            "ios": v.get("ProductVersion") or "?",
            "os": f"{'iPadOS' if product_type.startswith('iPad') else 'iOS'} {v.get('ProductVersion') or '?'}",
            "serial": v.get("SerialNumber") or "?",
            "udid": v.get("UniqueDeviceID") or serial,
        }
        on_status("Đang đọc dữ liệu pin...")
        diag = DiagnosticsService(lockdown=lockdown)
        try:
            raw = await diag.get_battery()
        finally:
            await diag.close()
    finally:
        await lockdown.close()
    if not raw:
        raise RuntimeError("Thiết bị không trả về dữ liệu pin.")
    return info, raw, analyze(raw, info["product_type"])
