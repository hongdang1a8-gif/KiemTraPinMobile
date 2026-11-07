"""
Tao data/battery_db.json: ma may Android -> dung luong pin hang cong bo.

Dau vao:
  data/pin_hang/*.csv            bang tu tong hop (brand,name,capacity_mah,source_type,source_url,note)
                                 `name` phai trung ten trong danh sach Google Play.
  data/google_play_devices.json  danh sach chinh thuc Google Play: ma may -> {brand, name}
                                 (nguon: github.com/bsthen/device-models, tu supported_devices.csv cua Google)

Chay:  .venv\\Scripts\\python.exe tools\\build_battery_db.py
In ra cac dong khong khop ten / trung lap de sua lai CSV.
"""

from __future__ import annotations

import csv
import datetime as dt
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"


def norm(name: str) -> str:
    return re.sub(r"\s+", " ", name.strip().lower())


def main() -> int:
    google = json.loads((DATA / "google_play_devices.json").read_text(encoding="utf-8"))
    by_name: dict[str, list[str]] = {}
    for code, v in google.items():
        by_name.setdefault(norm(v.get("name", "")), []).append(code)

    rows: list[dict[str, str]] = []
    for f in sorted((DATA / "pin_hang").glob("*.csv")):
        with f.open(encoding="utf-8-sig", newline="") as fh:
            for i, r in enumerate(csv.DictReader(fh), start=2):
                r = {k.strip(): (v or "").strip() for k, v in r.items() if k}
                r["_where"] = f"{f.name}:{i}"
                rows.append(r)

    problems: list[str] = []
    entries: dict[str, dict] = {}  # norm name -> entry
    for r in rows:
        try:
            mah = int(r["capacity_mah"])
        except (KeyError, ValueError):
            problems.append(f"{r['_where']}: dung lượng không hợp lệ '{r.get('capacity_mah')}'")
            continue
        if not 1000 <= mah <= 15000:  # da co may pin >10000 mAh (vd realme P4 Power 10001)
            problems.append(f"{r['_where']}: dung lượng ngoài khoảng hợp lý: {mah}")
            continue
        if not r.get("source_url", "").startswith("http"):
            problems.append(f"{r['_where']}: thiếu link nguồn")
            continue
        key = norm(r["name"])
        if key not in by_name:
            problems.append(f"{r['_where']}: tên '{r['name']}' không có trong danh sách Google Play")
            continue
        if key in entries and entries[key]["mah"] != mah:
            problems.append(f"{r['_where']}: '{r['name']}' trùng với dòng khác nhưng khác dung lượng "
                            f"({entries[key]['mah']} vs {mah}) -> bỏ cả hai, cần kiểm tra")
            entries[key]["conflict"] = True
            continue
        entries[key] = {
            "brand": r.get("brand", ""), "name": r["name"], "mah": mah,
            "source_type": r.get("source_type", ""), "source_url": r["source_url"], "note": r.get("note", ""),
        }

    entries = {k: v for k, v in entries.items() if not v.pop("conflict", False)}
    models = {}
    for key, e in entries.items():
        for code in by_name[key]:
            models[code.upper()] = key
    out = {
        "format": 1,  # tang khi doi cau truc (updater.DB_FORMAT): app cu se khong nhan ban khong doc duoc
        "generated": dt.date.today().isoformat(),
        "sources": {
            "codes": "Google Play supported devices (github.com/bsthen/device-models, Apache-2.0)",
            "capacity": "data/pin_hang/*.csv - tổng hợp có link nguồn từng dòng",
        },
        "entries": entries,   # ten chuan hoa -> thong tin
        "models": models,     # MA MAY (viet hoa) -> ten chuan hoa
    }
    (DATA / "battery_db.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")

    by_type: dict[str, int] = {}
    for e in entries.values():
        by_type[e["source_type"]] = by_type.get(e["source_type"], 0) + 1
    print(f"Dòng máy: {len(entries)}  |  Mã máy phủ được: {len(models)}  |  Nguồn: {by_type}")
    if problems:
        print(f"\n{len(problems)} vấn đề:")
        for p in problems:
            print("  -", p)
    return 0


if __name__ == "__main__":
    sys.exit(main())
