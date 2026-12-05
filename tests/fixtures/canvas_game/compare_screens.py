"""Compare the canvas fixture's two screenshots (half-size and full-size
canvas upload, D-067).

    python3 tests/fixtures/canvas_game/compare_screens.py canvas-full.png canvas-half.png

Prints the mean and largest per-channel difference, the share of pixels that
differ by more than 48, and where the dark lines are in each picture (the
columns and rows that are mostly dark). The two must put the grid in the same
places; small differences along edges are the half-size texture's filtering.
Stdlib only (8-bit RGB/RGBA PNGs, as Ren'Py's screenshots are).
"""

import struct
import sys
import zlib


def read_png(path):
    data = open(path, "rb").read()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("%s: not a PNG" % path)
    pos, idat, w = 8, b"", 0
    while pos < len(data):
        n, kind = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + n]
        pos += 12 + n
        if kind == b"IHDR":
            w, h, depth, ctype, _c, _f, interlace = struct.unpack(">IIBBBBB", body)
            if depth != 8 or ctype not in (2, 6) or interlace:
                raise ValueError("%s: unsupported PNG (depth %d, colour type %d)" % (path, depth, ctype))
            bpp = 3 if ctype == 2 else 4
        elif kind == b"IDAT":
            idat += body
    raw = zlib.decompress(idat)
    stride = w * bpp
    rows, prev, i = [], bytearray(stride), 0
    for _y in range(h):
        f, line = raw[i], bytearray(raw[i + 1:i + 1 + stride])
        i += 1 + stride
        for x in range(stride):
            a = line[x - bpp] if x >= bpp else 0
            b = prev[x]
            c = prev[x - bpp] if x >= bpp else 0
            if f == 1:
                line[x] = (line[x] + a) & 255
            elif f == 2:
                line[x] = (line[x] + b) & 255
            elif f == 3:
                line[x] = (line[x] + (a + b) // 2) & 255
            elif f == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[x] = (line[x] + (a if pa <= pb and pa <= pc else (b if pb <= pc else c))) & 255
        rows.append([tuple(line[x * bpp:x * bpp + 3]) for x in range(w)])
        prev = line
    return w, h, rows


def dark_lines(w, h, rows):
    """Columns and rows where most pixels are dark (the grid's lines)."""
    def dark(px):
        return sum(px) < 150

    cols = [x for x in range(w) if sum(dark(rows[y][x]) for y in range(h)) > h * 0.6]
    lines = [y for y in range(h) if sum(dark(rows[y][x]) for x in range(w)) > w * 0.6]

    def spans(values):
        out = []
        for v in values:
            if out and v == out[-1][1] + 1:
                out[-1][1] = v
            else:
                out.append([v, v])
        return [(a + b) / 2.0 for a, b in out]

    return spans(cols), spans(lines)


def main(full_path, half_path):
    fw, fh, full = read_png(full_path)
    hw, hh, half = read_png(half_path)
    if (fw, fh) != (hw, hh):
        print("sizes differ: %dx%d and %dx%d" % (fw, fh, hw, hh))
        return 1
    total = worst = big = 0
    for y in range(fh):
        for x in range(fw):
            d = max(abs(a - b) for a, b in zip(full[y][x], half[y][x]))
            total += d
            worst = max(worst, d)
            big += d > 48
    n = fw * fh
    print("%dx%d: mean difference %.2f, largest %d, %.2f%% of pixels differ by more than 48"
          % (fw, fh, total / n, worst, 100.0 * big / n))
    for name, rows in (("full", full), ("half", half)):
        colours = {px for row in rows[::7] for px in row[::7]}
        if len(colours) < 3:
            print("%s: the picture is blank (%s); nothing to compare" % (name, sorted(colours)[:3]))
            return 3
    fc, fr = dark_lines(fw, fh, full)
    hc, hr = dark_lines(hw, hh, half)
    print("grid columns full %s" % fc)
    print("grid columns half %s" % hc)
    print("grid rows    full %s" % fr)
    print("grid rows    half %s" % hr)
    same = len(fc) >= 4 and len(fr) >= 3 and len(fc) == len(hc) and len(fr) == len(hr) and all(
        abs(a - b) <= 1.0 for a, b in zip(fc + fr, hc + hr))
    print("grid in the same places (within 1 pixel): %s" % ("yes" if same else "NO"))
    return 0 if same else 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
