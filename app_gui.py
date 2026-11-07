"""
Kiem Tra Pin iPhone - ban giao dien (Tkinter).

Tu dong phat hien iPhone/iPad cam qua USB, doc pin va hien thi ket qua.
Chay:  .venv\\Scripts\\pythonw.exe app_gui.py   hoac file KiemTraPin.exe
"""

from __future__ import annotations

import asyncio
import ctypes
import os
import queue
import sys
import threading
import time
import webbrowser
from pathlib import Path
from typing import Any, Optional


def _ensure_tcl() -> None:
    """Tim thu muc Tcl/Tk khi Python cai dat lech (exe va thu vien chuan nam o 2 noi khac nhau)."""
    if getattr(sys, "frozen", False) or os.environ.get("TCL_LIBRARY"):
        return
    roots = {Path(sys.base_prefix), Path(sys.prefix)}
    roots |= {Path(p).parent for p in sys.path if p.lower().endswith(("\\lib", "/lib"))}
    for root in roots:
        tcl_root = root / "tcl"
        for tcl_dir in sorted(tcl_root.glob("tcl[89].*")):
            if (tcl_dir / "init.tcl").exists():
                tk_dir = tcl_root / tcl_dir.name.replace("tcl", "tk", 1)
                os.environ["TCL_LIBRARY"] = str(tcl_dir)
                if tk_dir.exists():
                    os.environ["TK_LIBRARY"] = str(tk_dir)
                return


_ensure_tcl()

import tkinter as tk  # noqa: E402

from tkinter import messagebox  # noqa: E402

import android_core  # noqa: E402
import pin_core as core  # noqa: E402
import updater  # noqa: E402
from version import __version__  # noqa: E402

try:  # chu sac net tren man hinh DPI cao
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:  # noqa: BLE001
    pass

# ------------------------------------------------------------------ theme --
BG = "#F3F5F9"
CARD = "#FFFFFF"
TEXT = "#111827"
MUTED = "#6B7280"
BORDER = "#E3E7EE"
TRACK = "#E5E7EB"
ACCENT = "#2563EB"
GOOD, WARN, BAD, GREY = "#16A34A", "#D97706", "#DC2626", "#9CA3AF"
LEVEL_COLOR = [GOOD, WARN, BAD, "#6B7280"]
LEVEL_BG = ["#DCFCE7", "#FEF3C7", "#FEE2E2", "#F3F4F6"]

FONT = "Segoe UI"
F_TITLE = (FONT, 17, "bold")
F_H1 = (FONT, 15, "bold")
F_BODY = (FONT, 10)
F_SMALL = (FONT, 9)
F_VALUE = (FONT, 15, "bold")
F_GAUGE = (FONT, 26, "bold")


SCALE = 1.0  # he so DPI, dat trong main()


def px(n: float) -> int:
    """Doi kich thuoc thiet ke (o 100%) sang pixel thuc theo DPI man hinh."""
    return int(round(n * SCALE))


def resource(name: str) -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / name


def health_color(a: dict[str, Any]) -> str:
    h = a["health"]
    if h is None or a["capacity_suspicious"]:
        return GREY
    return GOOD if h >= 85 else WARN if h >= 80 else BAD


# ----------------------------------------------------------------- worker --
class Worker(threading.Thread):
    """Luong nen: quet thiet bi moi 2 giay, doc pin thiet bi moi cam, gui ket qua qua queue."""

    ANDROID_STATE_MSG = {
        "unauthorized": "Trên điện thoại đang hiện “Cho phép gỡ lỗi USB?” → bấm Cho phép "
                        "(nên tích “Luôn cho phép từ máy tính này”). Nếu không thấy, rút cáp ra cắm lại.",
        "offline": "Điện thoại đang ngoại tuyến. Mở khoá màn hình, rút cáp ra cắm lại.",
    }

    def __init__(self, out: "queue.Queue[tuple[str, Any]]") -> None:
        super().__init__(daemon=True)
        self.out = out
        self.recheck: "queue.Queue[str]" = queue.Queue()
        self.done: set[str] = set()
        adb_path = android_core.find_adb()
        self.adb = android_core.Adb(adb_path) if adb_path else None
        self._tick_count = 0
        self._usb_phones: list[dict[str, str]] = []

    def run(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        while True:
            try:
                self._tick(loop)
            except Exception as e:  # noqa: BLE001 - khong de luong nen chet
                self.out.put(("fatal", str(e)))
            time.sleep(2)

    def _tick(self, loop: asyncio.AbstractEventLoop) -> None:
        found: list[tuple[str, str]] = []  # (id, nhan tam) - id = "ios:<udid>" | "and:<serial>"
        apple_ok = True
        try:
            found += [(f"ios:{s}", "iPhone / iPad") for s in loop.run_until_complete(core.list_usb_serials())]
        except core.AppleServiceMissing:
            apple_ok = False
        android: list[dict[str, str]] = []
        if self.adb:
            try:
                android = self.adb.devices()
            except Exception as e:  # noqa: BLE001
                self.out.put(("fatal", f"adb: {e}"))
        found += [(f"and:{d['serial']}", f"Android · {d['model']}" if d["model"] else "Android") for d in android]

        # Dien thoai Android cam nhung chua bat Go loi USB (ADB khong thay) - quet ~6 giay/lan vi cham
        self._tick_count += 1
        if self._tick_count % 3 == 1:
            self._usb_phones = android_core.detect_usb_phones({d["serial"] for d in android})
        found += [(f"usb:{p['key']}", p["name"]) for p in self._usb_phones]

        self.out.put(("env", {"apple": apple_ok, "adb": self.adb is not None}))
        self.out.put(("devices", found))
        for p in self._usb_phones:
            self.out.put(("need_debug", (f"usb:{p['key']}", p)))

        ids = {i for i, _ in found}
        self.done &= ids  # may da rut -> lan cam sau doc lai
        while not self.recheck.empty():
            self.done.discard(self.recheck.get_nowait())
        and_state = {f"and:{d['serial']}": d["state"] for d in android}

        for dev_id, _ in found:
            if dev_id in self.done or dev_id.startswith("usb:"):
                continue
            platform, serial = dev_id.split(":", 1)
            if platform == "and" and and_state[dev_id] != "device":
                msg = self.ANDROID_STATE_MSG.get(and_state[dev_id], f"Trạng thái ADB: {and_state[dev_id]}")
                self.out.put(("reading", (dev_id, msg)))
                continue  # chua danh dau done -> lan quet sau thu lai
            self.done.add(dev_id)
            self.out.put(("reading", (dev_id, "Đang kết nối thiết bị...")))
            try:
                if platform == "ios":
                    info, raw, a = loop.run_until_complete(
                        core.read_device(serial, on_status=lambda m, i=dev_id: self.out.put(("reading", (i, m))))
                    )
                else:
                    self.out.put(("reading", (dev_id, "Đang đọc dữ liệu pin...")))
                    info, raw, a = self.adb.read_device(serial)  # type: ignore[union-attr]
                path = core.save_report(info, core.build_report(info, a), raw)
                self.out.put(("result", (dev_id, info, a, path, raw)))
            except Exception as e:  # noqa: BLE001
                self.out.put(("error", (dev_id, str(e) or type(e).__name__)))

    def shutdown(self) -> None:
        if self.adb:
            self.adb.shutdown()


# -------------------------------------------------------------------- app --
class App:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        root.title("Kiểm Tra Pin Điện Thoại")
        root.configure(bg=BG)
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        w, h = min(px(1000), int(sw * 0.94)), min(px(740), int(sh * 0.88))
        root.geometry(f"{w}x{h}+{(sw - w) // 2}+{max(0, (sh - h) // 2 - px(20))}")
        root.minsize(min(px(860), w), min(px(640), h))
        try:
            root.iconbitmap(default=str(resource("icon.ico")))
        except tk.TclError:
            pass

        self.q: "queue.Queue[tuple[str, Any]]" = queue.Queue()
        self.worker = Worker(self.q)
        self.devices: dict[str, dict[str, Any]] = {}  # id -> state
        self.labels: dict[str, str] = {}  # id -> nhan tam khi chua doc xong
        self.order: list[str] = []
        self.selected: Optional[str] = None
        self.env = {"apple": True, "adb": True}
        self._last_view_key: Any = None

        self._build_layout()
        self.render()
        self.worker.start()
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        root.after(150, self.poll)
        root.after(1500, self.check_updates)  # kiem tra ban moi khi mo app (chay nen)

    def on_close(self) -> None:
        self.worker.shutdown()  # tat adb server neu app da bat
        self.root.destroy()

    # ------------------------------------------------------- cap nhat OTA --
    def check_updates(self, manual: bool = False) -> None:
        if manual:
            self.status.configure(text="Đang kiểm tra cập nhật...", fg=MUTED)

        def job() -> None:
            try:
                rel = updater.latest_release()
            except updater.UpdateError as e:
                if manual:
                    self.q.put(("status", str(e)))
                return
            try:
                msg = updater.update_battery_db(rel)
                if msg:
                    self.q.put(("status", msg))
            except updater.UpdateError as e:
                self.q.put(("status", str(e)))
            if updater.app_update_available(rel):
                self.q.put(("update_available", rel))
            elif manual:
                self.q.put(("status", f"Bạn đang dùng bản mới nhất (v{__version__})."))

        threading.Thread(target=job, daemon=True).start()

    def start_app_update(self) -> None:
        rel = self.pending_release
        if not rel or getattr(self, "_updating", False):
            return
        if not updater.FROZEN:
            webbrowser.open(rel["url"])
            return
        notes = rel["notes"][:700] + ("..." if len(rel["notes"]) > 700 else "")
        if not messagebox.askyesno(
            "Cập nhật", f"Cập nhật lên phiên bản v{rel['version']}?\n\n{notes}\n\n"
                        "Ứng dụng sẽ tự đóng và mở lại sau khi tải xong."):
            return
        self._updating = True
        self.update_btn.configure(text="Đang tải...")

        def job() -> None:
            last = [-1]

            def prog(done: int, total: int) -> None:
                pct = int(done * 100 / total) if total else 0
                if pct != last[0]:
                    last[0] = pct
                    self.q.put(("update_progress", pct))

            try:
                self.q.put(("update_ready", updater.download_app(rel, prog)))
            except Exception as e:  # noqa: BLE001
                self.q.put(("update_error", str(e)))

        threading.Thread(target=job, daemon=True).start()

    # ---------------------------------------------------------- layout --
    def _build_layout(self) -> None:
        # footer truoc (side=bottom) de luon hien du cua so nho
        foot = tk.Frame(self.root, bg=BG)
        foot.pack(side="bottom", fill="x", padx=24, pady=(0, 12))
        self._button(foot, "Mở thư mục báo cáo", self.open_reports, primary=False).pack(side="right")
        self._button(foot, "Kiểm tra cập nhật", lambda: self.check_updates(manual=True), primary=False).pack(
            side="right", padx=(0, 8))
        tk.Label(foot, text=f"v{__version__}", font=F_SMALL, bg=BG, fg=GREY).pack(side="right", padx=(0, 12))
        self.status = tk.Label(foot, text="", font=F_SMALL, bg=BG, fg=MUTED)
        self.status.pack(side="left")

        # thanh bao co ban moi (an cho toi khi co)
        self.update_bar = tk.Frame(self.root, bg="#EFF6FF", highlightthickness=1, highlightbackground="#BFDBFE")
        self.update_msg = tk.Label(self.update_bar, text="", font=F_BODY, bg="#EFF6FF", fg=TEXT)
        self.update_msg.pack(side="left", padx=12, pady=6)
        self.update_btn = self._button(self.update_bar, "Cập nhật ngay", self.start_app_update)
        self.update_btn.configure(padx=12, pady=3)
        self.update_btn.pack(side="right", padx=8, pady=4)
        self.pending_release: Optional[dict[str, Any]] = None

        header = tk.Frame(self.root, bg=BG)
        header.pack(fill="x", padx=24, pady=(14, 6))
        tk.Label(header, text="Kiểm Tra Pin Điện Thoại", font=F_TITLE, bg=BG, fg=TEXT).pack(anchor="w")
        tk.Label(
            header,
            text="iPhone · iPad · Android  —  cắm cáp USB vào máy tính, kết quả hiện tự động.",
            font=F_BODY, bg=BG, fg=MUTED,
        ).pack(anchor="w", pady=(2, 0))

        body = self.body = tk.Frame(self.root, bg=BG)
        body.pack(fill="both", expand=True, padx=24, pady=(4, 8))

        # sidebar
        side = self._card(body, width=px(230))
        side.pack(side="left", fill="y", padx=(0, 16))
        side.pack_propagate(False)
        tk.Label(side, text="THIẾT BỊ ĐANG CẮM", font=(FONT, 9, "bold"), bg=CARD, fg=MUTED).pack(
            anchor="w", padx=16, pady=(14, 6)
        )
        self.side_list = tk.Frame(side, bg=CARD)
        self.side_list.pack(fill="both", expand=True, padx=8)

        # main
        self.main = self._card(body)
        self.main.pack(side="left", fill="both", expand=True)

    def _card(self, parent: tk.Widget, **kw: Any) -> tk.Frame:
        return tk.Frame(parent, bg=CARD, highlightthickness=1, highlightbackground=BORDER, **kw)

    def _button(self, parent: tk.Widget, text: str, cmd: Any, primary: bool = True) -> tk.Label:
        bg, fg, hover = (ACCENT, "white", "#1D4ED8") if primary else (CARD, TEXT, "#EEF2F7")
        b = tk.Label(
            parent, text=text, font=(FONT, 10, "bold" if primary else "normal"), bg=bg, fg=fg,
            padx=16, pady=7, cursor="hand2", highlightthickness=0 if primary else 1,
            highlightbackground=BORDER,
        )
        b.bind("<Button-1>", lambda _e: cmd())
        b.bind("<Enter>", lambda _e: b.configure(bg=hover))
        b.bind("<Leave>", lambda _e: b.configure(bg=bg))
        return b

    # ---------------------------------------------------------- events --
    def poll(self) -> None:
        changed = False
        try:
            while True:
                kind, data = self.q.get_nowait()
                changed |= self.handle(kind, data)
        except queue.Empty:
            pass
        if changed:
            self.render()
        self.root.after(150, self.poll)

    def handle(self, kind: str, data: Any) -> bool:
        if kind == "env":
            changed = data != self.env
            self.env = data
            return changed
        if kind == "fatal":
            self.status.configure(text=f"Lỗi: {data}")
            return False
        if kind == "status":
            self.status.configure(text=data, fg=MUTED)
            return False
        if kind == "update_available":
            self.pending_release = data
            self.update_msg.configure(text=f"Có phiên bản mới v{data['version']} (bạn đang dùng v{__version__}).")
            self.update_btn.configure(text="Cập nhật ngay")
            self.update_bar.pack(side="top", fill="x", padx=24, pady=(0, 8), before=self.body)
            return False
        if kind == "update_progress":
            self.update_msg.configure(text=f"Đang tải bản v{self.pending_release['version']}... {data}%")
            return False
        if kind == "update_ready":
            self.update_msg.configure(text="Đã tải xong. Ứng dụng sẽ đóng và tự mở lại bản mới...")
            self.root.update_idletasks()
            try:
                updater.install_and_restart(data)
            except Exception as e:  # noqa: BLE001
                self.handle("update_error", str(e))
                return False
            self.root.after(300, self.on_close)
            return False
        if kind == "update_error":
            self._updating = False
            self.update_btn.configure(text="Thử lại")
            self.update_msg.configure(text=str(data))
            messagebox.showerror("Cập nhật", f"{data}\n\nCó thể tải bản mới tại:\n{updater.RELEASES_PAGE}")
            return False

        if kind == "devices":
            ids = [i for i, _ in data]
            self.labels.update(dict(data))
            if ids == self.order:
                return False
            for s in ids:
                self.devices.setdefault(s, {"state": "reading", "msg": "Đang kết nối thiết bị..."})
            for s in list(self.devices):
                if s not in ids:
                    del self.devices[s]
            self.order = ids
            if self.selected not in self.devices:
                self.selected = self.order[0] if self.order else None
            return True

        serial = data[0]
        if kind == "need_debug":
            old = self.devices.get(serial, {})
            if old.get("state") == "need_debug":
                return False
            self.devices[serial] = {"state": "need_debug", "phone": data[1]}
            if serial not in self.order:
                self.order.append(serial)
            return True
        if kind == "reading":
            old = self.devices.get(serial, {})
            if old.get("state") == "reading" and old.get("msg") == data[1]:
                return False
            self.devices[serial] = {**old, "state": "reading", "msg": data[1]}
        elif kind == "result":
            _, info, a, path, raw = data
            self.devices[serial] = {"state": "result", "info": info, "a": a, "path": path, "raw": raw}
            self.selected = serial
            self.status.configure(text=f"Đã lưu báo cáo: {path.name}")
        elif kind == "error":
            self.devices[serial] = {**self.devices.get(serial, {}), "state": "error", "msg": data[1]}
        if serial not in self.order:
            self.order.append(serial)
        if self.selected is None:
            self.selected = serial
        return True

    def select(self, serial: str) -> None:
        self.selected = serial
        self.render()

    def recheck(self) -> None:
        if self.selected:
            self.devices[self.selected] = {
                **self.devices.get(self.selected, {}), "state": "reading", "msg": "Đang đọc lại..."
            }
            self.worker.recheck.put(self.selected)
            self.render()

    def open_reports(self) -> None:
        core.REPORT_DIR.mkdir(exist_ok=True)
        os.startfile(core.REPORT_DIR)  # type: ignore[attr-defined]

    def open_file(self, path: Any) -> None:
        os.startfile(path)  # type: ignore[attr-defined]

    # ---------------------------------------------------------- render --
    def render(self) -> None:
        self._render_sidebar()
        dev = self.devices.get(self.selected) if self.selected else None
        key = (tuple(self.env.items()), self.selected, id(dev), dev and dev.get("state"), dev and dev.get("msg"))
        if key == self._last_view_key:
            return
        self._last_view_key = key
        for w in self.main.winfo_children():
            w.destroy()
        if dev is None:
            self._view_empty()
        elif dev["state"] == "result":
            self._view_result(dev)
        elif dev["state"] == "need_debug":
            self._view_need_debug(dev["phone"])
        elif dev["state"] == "error":
            self._view_message("Không đọc được thiết bị", dev["msg"], BAD, retry=True)
        else:
            self._view_message("Đang đọc thiết bị...", dev.get("msg", ""), ACCENT)

    def _render_sidebar(self) -> None:
        for w in self.side_list.winfo_children():
            w.destroy()
        if not self.order:
            tk.Label(self.side_list, text="Chưa có thiết bị", font=F_BODY, bg=CARD, fg=MUTED).pack(
                anchor="w", padx=8, pady=6
            )
            return
        for s in self.order:
            d = self.devices.get(s, {})
            sel = s == self.selected
            bg = "#EAF1FF" if sel else CARD
            item = tk.Frame(self.side_list, bg=bg, cursor="hand2")
            item.pack(fill="x", pady=2)
            if d.get("state") == "result":
                a, info = d["a"], d["info"]
                dot, name, sub = LEVEL_COLOR[a["level"]], info["name"], info["model"]
            elif d.get("state") == "error":
                dot, name, sub = BAD, "Lỗi đọc thiết bị", self.labels.get(s, "")
            elif d.get("state") == "need_debug":
                dot, name, sub = WARN, d["phone"]["name"], "Chưa bật Gỡ lỗi USB"
            else:
                dot, name, sub = ACCENT, "Đang đọc...", self.labels.get(s, "")
            c = tk.Canvas(item, width=px(12), height=px(12), bg=bg, highlightthickness=0)
            c.create_oval(px(2), px(2), px(11), px(11), fill=dot, outline=dot)
            c.pack(side="left", padx=(10, 8), pady=10)
            txt = tk.Frame(item, bg=bg)
            txt.pack(side="left", fill="x", expand=True, pady=6)
            tk.Label(txt, text=name, font=(FONT, 10, "bold"), bg=bg, fg=TEXT, anchor="w",
                     wraplength=px(170), justify="left").pack(fill="x")
            tk.Label(txt, text=sub, font=F_SMALL, bg=bg, fg=MUTED, anchor="w").pack(fill="x")
            for w in (item, c, txt, *txt.winfo_children()):
                w.bind("<Button-1>", lambda _e, s=s: self.select(s))

    # ----------------------------------------------------------- views --
    def _center_box(self) -> tk.Frame:
        box = tk.Frame(self.main, bg=CARD)
        box.place(relx=0.5, rely=0.45, anchor="center")
        return box

    def _draw_phone(self, parent: tk.Widget, color: str) -> None:
        c = tk.Canvas(parent, width=px(90), height=px(120), bg=CARD, highlightthickness=0)
        c.create_rectangle(22, 6, 68, 96, outline=color, width=px(3))
        c.create_line(38, 13, 52, 13, fill=color, width=px(3))
        c.create_line(45, 96, 45, 116, fill=color, width=px(3))
        c.create_rectangle(37, 104, 53, 112, outline=color, width=px(2), fill=CARD)
        c.scale("all", 0, 0, SCALE, SCALE)
        c.pack(pady=(0, 10))

    def _view_empty(self) -> None:
        box = self._center_box()
        self._draw_phone(box, GREY)
        tk.Label(box, text="Chưa có điện thoại nào được cắm", font=F_H1, bg=CARD, fg=TEXT).pack()
        tk.Label(box, text="Cắm điện thoại vào máy tính bằng cáp USB rồi làm theo hướng dẫn:",
                 font=F_BODY, bg=CARD, fg=MUTED).pack(pady=(4, 14))
        cols = tk.Frame(box, bg=CARD)
        cols.pack()
        ios_steps = (
            "1.  Mở khoá màn hình\n"
            "2.  Bấm “Tin cậy” (Trust)\n"
            "3.  Nhập mật mã nếu được hỏi"
        )
        and_steps = (
            "1.  Cài đặt → Thông tin điện thoại → chạm 7 lần\n"
            "     vào “Số hiệu bản tạo” (Build number)\n"
            "2.  Vào “Tuỳ chọn nhà phát triển” → bật “Gỡ lỗi USB”\n"
            "3.  Cắm cáp → bấm “Cho phép” khi điện thoại hỏi"
        )
        self._guide_col(cols, "iPhone / iPad", ios_steps,
                        None if self.env["apple"] else ("Máy tính chưa có driver Apple.", "Tải Apple Devices",
                                                        lambda: webbrowser.open(core.APPLE_DEVICES_URL)))
        tk.Frame(cols, bg=BORDER, width=1).pack(side="left", fill="y", padx=px(22))
        self._guide_col(cols, "Android", and_steps,
                        None if self.env["adb"] else ("Thiếu công cụ ADB của Google.", "Tải Platform-Tools",
                                                      lambda: webbrowser.open(android_core.PLATFORM_TOOLS_URL)))

    # Duong dan toi "So hieu ban tao" theo hang (ten muc co the khac chut tuy phien ban)
    BUILD_NUMBER_HINT = {
        "Samsung": "Cài đặt → Thông tin điện thoại → Thông tin phần mềm → chạm 7 lần vào “Số hiệu bản tạo”",
        "Xiaomi": "Cài đặt → Giới thiệu điện thoại → chạm 7 lần vào “Phiên bản HyperOS” (hoặc “Phiên bản MIUI”)",
        "OPPO / realme": "Cài đặt → Giới thiệu điện thoại → Phiên bản → chạm 7 lần vào “Số hiệu bản tạo”",
        "OnePlus": "Cài đặt → Giới thiệu điện thoại → Phiên bản → chạm 7 lần vào “Số hiệu bản tạo”",
        "vivo": "Cài đặt → Giới thiệu điện thoại → Thông tin phần mềm → chạm 7 lần vào “Phiên bản phần mềm”",
        "Google": "Cài đặt → Giới thiệu về điện thoại → chạm 7 lần vào “Số bản dựng”",
    }

    def _view_need_debug(self, phone: dict[str, str]) -> None:
        box = self._center_box()
        self._draw_phone(box, WARN)
        tk.Label(box, text=f"Đã thấy: {phone['name']}", font=F_H1, bg=CARD, fg=TEXT).pack()
        tk.Label(box, text="Máy chưa bật “Gỡ lỗi USB” nên chưa đọc được pin. Làm theo các bước dưới đây "
                           "(chỉ cần làm 1 lần cho mỗi máy):",
                 font=F_BODY, bg=CARD, fg=MUTED, wraplength=px(560), justify="center").pack(pady=(6, 14))
        hint = self.BUILD_NUMBER_HINT.get(
            phone.get("brand", ""), "Cài đặt → Thông tin điện thoại → chạm 7 lần vào “Số hiệu bản tạo” (Build number)")
        steps = [
            f"{hint}. Máy báo “Bạn đã là nhà phát triển” là được.",
            "Quay lại Cài đặt, tìm “Tuỳ chọn nhà phát triển” (thường nằm trong Hệ thống hoặc Cài đặt bổ sung) "
            "→ bật “Gỡ lỗi USB”.",
            "Rút cáp ra cắm lại → trên điện thoại hiện “Cho phép gỡ lỗi USB?” → bấm Cho phép.",
        ]
        lst = tk.Frame(box, bg=CARD)
        lst.pack()
        for i, s in enumerate(steps, 1):
            row = tk.Frame(lst, bg=CARD)
            row.pack(fill="x", pady=3)
            tk.Label(row, text=f"{i}.", font=(FONT, 10, "bold"), bg=CARD, fg=ACCENT, width=2, anchor="ne").pack(
                side="left", anchor="n")
            tk.Label(row, text=s, font=F_BODY, bg=CARD, fg=TEXT, wraplength=px(520), justify="left",
                     anchor="w").pack(side="left", fill="x")
        tk.Label(box, text="Ứng dụng tự đọc pin ngay khi máy cho phép, không cần bấm gì thêm. "
                           "Tên mục cài đặt có thể khác đôi chút tuỳ phiên bản Android.",
                 font=F_SMALL, bg=CARD, fg=MUTED, wraplength=px(560), justify="center").pack(pady=(14, 0))

    def _guide_col(self, parent: tk.Widget, title: str, steps: str,
                   problem: Optional[tuple[str, str, Any]]) -> None:
        col = tk.Frame(parent, bg=CARD)
        col.pack(side="left", anchor="n")
        tk.Label(col, text=title, font=(FONT, 11, "bold"), bg=CARD, fg=TEXT, anchor="w").pack(fill="x")
        tk.Label(col, text=steps, font=F_BODY, bg=CARD, fg=MUTED, justify="left", anchor="w").pack(
            fill="x", pady=(6, 0))
        if problem:
            msg, btn, cmd = problem
            tk.Label(col, text=msg, font=F_BODY, bg=CARD, fg=BAD, anchor="w").pack(fill="x", pady=(10, 4))
            self._button(col, btn, cmd, primary=False).pack(anchor="w")

    def _view_message(self, title: str, msg: str, color: str, retry: bool = False) -> None:
        box = self._center_box()
        self._draw_phone(box, color)
        tk.Label(box, text=title, font=F_H1, bg=CARD, fg=TEXT).pack()
        tk.Label(box, text=msg, font=F_BODY, bg=CARD, fg=MUTED, wraplength=px(460), justify="center").pack(pady=(8, 0))
        if retry:
            self._button(box, "Thử lại", self.recheck).pack(pady=(16, 0))

    def _view_result(self, dev: dict[str, Any]) -> None:
        info, a = dev["info"], dev["a"]
        wrap = tk.Frame(self.main, bg=CARD)
        wrap.pack(fill="both", expand=True, padx=22, pady=16)

        # --- header (nut pack truoc de khong bi ten may dai che mat)
        top = tk.Frame(wrap, bg=CARD)
        top.pack(fill="x")
        self._button(top, "Kiểm tra lại", self.recheck).pack(side="right", anchor="n")
        self._button(top, "Xem báo cáo", lambda: self.open_file(dev["path"]), primary=False).pack(
            side="right", anchor="n", padx=(0, 8)
        )
        left = tk.Frame(top, bg=CARD)
        left.pack(side="left", fill="x", expand=True)
        tk.Label(left, text=info["name"], font=F_H1, bg=CARD, fg=TEXT, anchor="w").pack(fill="x")
        tk.Label(left, text=f"{info['model']}  ·  {core.os_text(info)}  ·  Serial {info['serial']}",
                 font=F_BODY, bg=CARD, fg=MUTED, anchor="w").pack(fill="x")

        # --- gauge + verdict
        mid = tk.Frame(wrap, bg=CARD)
        mid.pack(fill="x", pady=(12, 10))
        g = tk.Canvas(mid, width=px(180), height=px(172), bg=CARD, highlightthickness=0)
        g.pack(side="left")
        self._draw_gauge(g, a)

        vbox = tk.Frame(mid, bg=CARD)
        vbox.pack(side="left", fill="both", expand=True, padx=(22, 0))
        lv = a["level"]
        tk.Label(vbox, text=f"  {core.LEVEL_TEXT[lv]}  ", font=(FONT, 13, "bold"),
                 bg=LEVEL_BG[lv], fg=LEVEL_COLOR[lv], pady=4).pack(anchor="w", pady=(8, 10))
        if a["warnings"]:
            for w in a["warnings"]:
                row = tk.Frame(vbox, bg=CARD)
                row.pack(fill="x", pady=2)
                tk.Label(row, text="•", font=F_BODY, bg=CARD, fg=LEVEL_COLOR[lv]).pack(side="left", anchor="n")
                tk.Label(row, text=w, font=F_BODY, bg=CARD, fg=TEXT, wraplength=px(440), justify="left",
                         anchor="w").pack(side="left", fill="x", padx=(6, 0))
        else:
            tk.Label(vbox, text="Pin hoạt động tốt, chưa phát hiện vấn đề.", font=F_BODY, bg=CARD,
                     fg=TEXT).pack(anchor="w")
        extra = []
        if a.get("health_source"):
            extra.append(f"Nguồn số liệu sức khoẻ: {a['health_source']}")
        if a.get("android_health"):
            extra.append(f"Android báo tình trạng pin: {a['android_health']}")
        if extra:
            tk.Label(vbox, text="   ·   ".join(extra), font=F_SMALL, bg=CARD, fg=MUTED, anchor="w",
                     wraplength=px(460), justify="left").pack(fill="x", pady=(8, 0))
        if a.get("platform") == "android":
            self._spec_box(vbox, dev)

        # --- metric tiles
        grid = tk.Frame(wrap, bg=CARD)
        grid.pack(fill="both", expand=True)
        for i in range(3):
            grid.columnconfigure(i, weight=1, uniform="m")

        na = "Máy này không cung cấp"
        rated_label = a.get("rated_label", "thiết kế").capitalize()
        tiles = [
            ("Số chu kỳ sạc", f"{a['cycles']}" if a["cycles"] else "—",
             f"{rated_label}: {a['rated']} chu kỳ" if a["cycles"] else na,
             a["cycles"] / a["rated"] if a["cycles"] else None),
            ("Dung lượng tối đa", f"{a['nominal']} mAh" if a["nominal"] else "—",
             self._design_sub(a) if a["design"] else ("" if a["nominal"] else na), None),
            ("Mức pin hiện tại", f"{a['soc']}%" if a["soc"] is not None else "—",
             f"Điện áp {a['voltage'] / 1000:.2f} V" if a["voltage"] else "", (a["soc"] or 0) / 100),
            ("Nguồn sạc", f"{a['adapter_watts']} W" if a["external"] and a["adapter_watts"] else
             ("Không cắm sạc" if not a["external"] else "—"),
             core.charge_source_text(a) if a["external"] else "", None),
            ("Trạng thái sạc", core.charge_state_text(a).split(",")[0], self._state_sub(a), None),
            ("Nhiệt độ pin", f"{a['temp_c']} °C" if a["temp_c"] is not None else "—",
             na if a["temp_c"] is None else
             ("Bình thường" if a["temp_c"] < 40 else "Nóng"), None),
        ]
        for i, (title, value, sub, frac) in enumerate(tiles):
            self._tile(grid, title, value, sub, frac).grid(
                row=i // 3, column=i % 3, sticky="nsew", padx=(0 if i % 3 == 0 else 6, 0 if i % 3 == 2 else 6),
                pady=6,
            )

    @staticmethod
    def _design_sub(a: dict[str, Any]) -> str:
        if a.get("design_source") == "db":
            return f"Hãng công bố: {a['design']} mAh"
        return f"Thiết kế: {a['design']} mAh"

    def _spec_box(self, parent: tk.Widget, dev: dict[str, Any]) -> None:
        """Dung luong pin hang cong bo (tu danh sach co nguon) - chi doc, khong cho nhap tay."""
        a, info = dev["a"], dev["info"]
        spec = a.get("design_spec")
        warn = spec is None
        bg = "#FFFBEB" if warn else "#F8FAFC"
        box = tk.Frame(parent, bg=bg, highlightthickness=1, highlightbackground="#FCD34D" if warn else BORDER)
        box.pack(fill="x", pady=(12, 0))
        if spec:
            tk.Label(box, text=f"Dung lượng hãng công bố ({spec['name']}): {spec['mah']} mAh",
                     font=F_BODY, bg=bg, fg=TEXT).pack(side="left", padx=(10, 8), pady=8)
            link = tk.Label(box, text=f"Nguồn: {android_core.source_domain(spec['source_url'])} ↗",
                            font=(FONT, 9, "underline"), bg=bg, fg=ACCENT, cursor="hand2")
            link.pack(side="left", pady=8)
            link.bind("<Button-1>", lambda _e, u=spec["source_url"]: webbrowser.open(u))
        else:
            code = info.get("product_type", "?")
            tk.Label(box, text=f"Mẫu máy chưa có trong danh sách · Mã máy: {code}",
                     font=F_BODY, bg=bg, fg=TEXT).pack(side="left", padx=(10, 8), pady=8)
            btn = self._button(box, "Sao chép mã máy", lambda c=code: self.copy_text(c), primary=False)
            btn.configure(padx=10, pady=2)
            btn.pack(side="left", pady=6)

    def copy_text(self, text: str) -> None:
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.status.configure(text=f"Đã sao chép mã máy: {text}")

    @staticmethod
    def _state_sub(a: dict[str, Any]) -> str:
        parts = core.charge_state_text(a).split(", ", 1)
        sub = parts[1] if len(parts) > 1 else ""
        if a["voltage_capped"]:
            sub = (sub + " · " if sub else "") + "Trần điện áp đã bị hạ"
        return sub

    def _tile(self, parent: tk.Widget, title: str, value: str, sub: str, frac: Optional[float]) -> tk.Frame:
        t = tk.Frame(parent, bg="#F8FAFC", highlightthickness=1, highlightbackground=BORDER)
        tk.Label(t, text=title, font=F_SMALL, bg="#F8FAFC", fg=MUTED, anchor="w").pack(fill="x", padx=12, pady=(8, 0))
        tk.Label(t, text=value, font=F_VALUE, bg="#F8FAFC", fg=TEXT, anchor="w").pack(fill="x", padx=12)
        if frac is not None:
            bar = tk.Canvas(t, height=px(5), bg="#F8FAFC", highlightthickness=0)
            bar.pack(fill="x", padx=12, pady=(3, 1))
            color = BAD if frac > 1 else WARN if frac >= 0.8 and "chu kỳ" in sub else ACCENT
            bar.bind("<Configure>", lambda e, b=bar, f=frac, col=color: self._draw_bar(b, e.width, f, col))
        tk.Label(t, text=sub, font=F_SMALL, bg="#F8FAFC", fg=MUTED, anchor="w", wraplength=px(200),
                 justify="left").pack(fill="x", padx=12, pady=(1, 8))
        return t

    @staticmethod
    def _draw_bar(c: tk.Canvas, w: int, frac: float, color: str) -> None:
        c.delete("all")
        hgt = px(5)
        c.create_rectangle(0, 0, w, hgt, fill=TRACK, outline="")
        c.create_rectangle(0, 0, max(3, int(w * min(frac, 1))), hgt, fill=color, outline="")

    @staticmethod
    def _draw_gauge(c: tk.Canvas, a: dict[str, Any]) -> None:
        size = px(172)
        pad, stroke = px(12), px(14)
        box = (pad, pad, size - pad, size - pad)
        c.create_arc(*box, start=-45, extent=270, style="arc", width=stroke, outline=TRACK)
        color = health_color(a)
        h = a["health"]
        if h is not None and not a["capacity_suspicious"]:
            c.create_arc(*box, start=225, extent=-270 * min(h, 100) / 100, style="arc", width=stroke, outline=color)
            label = f"{h:.0f}%"
        else:
            label = "?"
        cx = size / 2
        c.create_text(cx, cx - px(10), text=label, font=F_GAUGE, fill=color if label != "?" else MUTED)
        if label != "?":
            sub = "Sức khoẻ pin"
        elif a.get("not_in_db"):
            sub = "Chưa có trong danh sách"
        elif a["capacity_suspicious"]:
            sub = "Số liệu bất thường" if a.get("platform") == "android" else "Pin không chính hãng?"
        else:
            sub = "Không có dữ liệu"
        c.create_text(cx, cx + px(26), text=sub, font=F_SMALL, fill=MUTED)
        if label != "?":
            c.create_text(cx, size - px(10), text="(ước tính)", font=(FONT, 8), fill=GREY)


def main() -> None:
    global SCALE
    root = tk.Tk()
    SCALE = max(1.0, root.winfo_fpixels("1i") / 96)
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
