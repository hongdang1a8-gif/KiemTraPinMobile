"""Tao icon.ico (hinh vien pin) cho ung dung. Chay 1 lan truoc khi build exe."""

from pathlib import Path

from PIL import Image, ImageDraw

S = 256
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
# nen bo tron
d.rounded_rectangle((8, 8, S - 8, S - 8), radius=56, fill="#2563EB")
# than pin
d.rounded_rectangle((52, 84, 196, 172), radius=16, outline="white", width=14)
d.rounded_rectangle((196, 110, 214, 146), radius=6, fill="white")
# muc pin
d.rounded_rectangle((70, 102, 156, 154), radius=6, fill="#4ADE80")

out = Path(__file__).resolve().parent / "icon.ico"
img.save(out, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
print("saved", out)
