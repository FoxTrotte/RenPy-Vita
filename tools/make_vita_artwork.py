#!/usr/bin/env python3
"""Builds the VPK's icon and LiveArea images from the owner's artwork
(assets/vita/artwork/, TEST_REPORT 7ca).

The Vita wants exact sizes and 8-bit palette PNGs (full-colour ones can show
blank in LiveArea or fail at install):
  sce_sys/icon0.png                    128 x 128   from artwork/icon0.png (1024, transparent corners kept)
  sce_sys/pic0.png                     960 x 544   plain black (see below)
  splash.png (not in sce_sys)          960 x 544   from artwork/pic0.png
  sce_sys/livearea/contents/bg0.png    840 x 500   from artwork/img0.png (white box = where the start button sits)
  sce_sys/livearea/contents/startup.png 280 x 158  from artwork/startup.png (281 wide: rightmost column trimmed)
Pillow resizes and reduces each image to 256 colours; tools/vita_icon.py
(the project's checked encoder, which knows Sony's limits) writes the
files. template.xml is written next to them.

The system shows sce_sys/pic0.png while the app starts, before any of its
code runs, and VitaGL's spinning logo follows it. The owner asked for the
logo first, then their picture until the menu is ready (TEST_REPORT 7cu): so
pic0 is black, and the picture is splash.png, which the app draws itself
after the logo (app.c show_splash). Needs Pillow:

    python3 tools/make_vita_artwork.py
"""

import os
import sys

from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from tools.vita_icon import LIVEAREA_LIMITS, encode_indexed_png  # noqa: E402
ART = os.path.join(ROOT, "assets", "vita", "artwork")
OUT = os.path.join(ROOT, "assets", "vita", "sce_sys")

# content-rev: the LiveArea's revision, raised when its contents change (2:
# the first release whose LiveArea reached a console, TEST_REPORT 7cf).
TEMPLATE = """<?xml version="1.0" encoding="utf-8"?>
<livearea style="a1" format-ver="01.00" content-rev="2">
  <livearea-background>
    <image>bg0.png</image>
  </livearea-background>
  <gate>
    <startup-image>startup.png</startup-image>
  </gate>
</livearea>
"""


def fit(img, size):
    """Exact size: scaled (Lanczos) when the aspect matches, otherwise the
    extra pixels on the right/bottom are cropped first."""

    w, h = size
    if img.size != size and abs(img.size[0] / img.size[1] - w / h) > 0.01:
        sw = min(img.size[0], round(img.size[1] * w / h))
        sh = min(img.size[1], round(img.size[0] * h / w))
        img = img.crop((0, 0, sw, sh))
    return img if img.size == size else img.resize(size, Image.LANCZOS)


def palette(img):
    """8-bit palette PNG; transparency kept (as the palette's alpha)."""

    if img.mode == "RGBA":
        return img.quantize(colors=256, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.FLOYDSTEINBERG)
    return img.convert("RGB").quantize(colors=256, method=Image.Quantize.MEDIANCUT,
                                       dither=Image.Dither.FLOYDSTEINBERG)


def build(src, dst, size, out=OUT, black=False):
    img = Image.new("RGB", size) if black else Image.open(os.path.join(ART, src))
    img = img.convert("RGBA") if "A" in img.getbands() or "transparency" in img.info else img.convert("RGB")
    reduced = palette(fit(img, size)).convert("RGBA")  # at most 256 colours
    data, colours = encode_indexed_png(reduced.size[0], reduced.size[1], reduced.tobytes())
    limit = LIVEAREA_LIMITS[os.path.basename(dst)]
    if len(data) > limit[2]:
        raise SystemExit("%s: %d bytes, over Sony's %d" % (dst, len(data), limit[2]))
    path = os.path.join(out, dst)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
    print("%-40s %dx%d, %d colours, %d bytes" % (dst, reduced.size[0], reduced.size[1], colours, len(data)))


def main():
    build("icon0.png", "icon0.png", (128, 128))
    build(None, "pic0.png", (960, 544), black=True)
    build("pic0.png", "splash.png", (960, 544), out=os.path.dirname(OUT))
    build("img0.png", "livearea/contents/bg0.png", (840, 500))
    build("startup.png", "livearea/contents/startup.png", (280, 158))
    with open(os.path.join(OUT, "livearea", "contents", "template.xml"), "w", newline="\n") as f:
        f.write(TEMPLATE)
    print("livearea/contents/template.xml")


if __name__ == "__main__":
    main()
