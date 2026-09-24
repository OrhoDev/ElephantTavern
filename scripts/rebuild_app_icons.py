"""Rebuild Windows/app icons from root icon.png into multi-size ICO + square PNG."""
from pathlib import Path

from PIL import Image, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
src = ROOT / "icon.png"
if not src.is_file():
    raise SystemExit(f"missing {src}")

im = Image.open(src).convert("RGBA")
w, h = im.size
side = max(w, h)
canvas = Image.new("RGBA", (side, side), (18, 18, 20, 255))
canvas.paste(im, ((side - w) // 2, (side - h) // 2), im)
canvas = canvas.filter(ImageFilter.UnsharpMask(radius=1.2, percent=120, threshold=2))

sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
out_ico = ROOT / "frontend" / "public" / "favicon.ico"
out_ico_root = ROOT / "icon.ico"
out_png = ROOT / "frontend" / "public" / "icon.png"

# Pillow expands one RGBA source into every entry in `sizes`.
canvas.save(out_ico, format="ICO", sizes=sizes)
canvas.save(out_ico_root, format="ICO", sizes=sizes)
canvas.resize((512, 512), Image.Resampling.LANCZOS).save(out_png, format="PNG", optimize=True)

import struct

for p in (out_ico, out_ico_root):
    data = p.read_bytes()
    _r, itype, count = struct.unpack_from("<HHH", data, 0)
    print(p.relative_to(ROOT), "bytes", len(data), "type", itype, "entries", count)
    off = 6
    for i in range(count):
        bw, bh, _c, _res, _planes, bpp, size, offset = struct.unpack_from("<BBBBHHII", data, off)
        print(" ", i, bw or 256, bh or 256, "bpp", bpp, "size", size)
        off += 16
print(out_png.relative_to(ROOT), "bytes", out_png.stat().st_size)
print("ok")
