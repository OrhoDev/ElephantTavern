"""Rebuild Windows/app icons from the elephant PNG into a multi-size ICO.

Source of truth is ``frontend/public/icon.png`` (the 512px mark). The ICO
must include 16/32/48 so Explorer, the taskbar, and Setup.exe do not
downscale a single 256px frame. The PNG is left as-is.
"""
from __future__ import annotations

import struct
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
src = ROOT / "frontend" / "public" / "icon.png"
if not src.is_file():
    src = ROOT / "icon.png"
if not src.is_file():
    raise SystemExit("missing frontend/public/icon.png (or root icon.png)")

im = Image.open(src).convert("RGBA")
w, h = im.size
side = max(w, h)
# Match the mark's own corner so letterboxing does not flash app chrome grey.
pad = im.getpixel((min(2, w - 1), min(2, h - 1)))
canvas = Image.new("RGBA", (side, side), pad)
canvas.paste(im, ((side - w) // 2, (side - h) // 2), im)

sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]

out_ico = ROOT / "frontend" / "public" / "favicon.ico"
out_ico_root = ROOT / "icon.ico"

# Save from the full canvas. Passing an already-resized 16px frame would
# drop every larger size.
canvas.save(out_ico, format="ICO", sizes=sizes)
out_ico_root.write_bytes(out_ico.read_bytes())

vite_svg = ROOT / "frontend" / "public" / "favicon.svg"
if vite_svg.is_file():
    vite_svg.unlink()

for p in (out_ico, out_ico_root):
    data = p.read_bytes()
    _r, itype, count = struct.unpack_from("<HHH", data, 0)
    print(p.relative_to(ROOT), "bytes", len(data), "type", itype, "entries", count)
    off = 6
    for i in range(count):
        bw, bh, _c, _res, _planes, bpp, size, offset = struct.unpack_from("<BBBBHHII", data, off)
        print(" ", i, bw or 256, bh or 256, "bpp", bpp, "size", size)
        off += 16
print("ok")
