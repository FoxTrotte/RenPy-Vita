#!/usr/bin/env python3
"""Convert a Ren'Py game's movies for RenPy-Vita on a PC (D-059, TEST_REPORT 7bz).

The PS Vita plays H.264 up to 1280x720 in hardware and nothing else
smoothly. RenPy-Vita can convert a game's movies on the Vita itself, slowly;
this does the same on a PC in a fraction of the time and writes the cache the
Vita reads:

    python convert_movies.py "path/to/My Game-1.0-pc"

(or double-click it and drag the game's folder into the window)

creates RenPy-Vita-cache/<game folder>/ (movies.txt and movies/...). Copy
that <game folder> directory into ux0:data/RenPy-Vita/cache/ on the Vita; the
folder name must be the game's folder name under ux0:data/RenPy-Vita/games/
(--name sets it). The game's own files are never changed.

Needs Python 3.8+ and FFmpeg 5.1+ (ffmpeg and ffprobe, with libx264, as the
usual builds for Windows, macOS and Linux have) in PATH, or --ffmpeg/--ffprobe.

The rules match the Vita's (assets/movie_convert.c, app/movie_prep.c):
same size limit (960x544, aspect kept, never enlarged), same x264 settings,
same "movies.txt" format and file fingerprint, so the Vita accepts the
result as if it had converted the movies itself.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys

MAX_W, MAX_H = 960, 544
CRF = 21
PRESET = "veryfast"
SETTINGS_ID = "h264-high-960x544-crf21-veryfast-mkv-v1"  # MOVIE_SETTINGS_ID in assets/movie_convert.h
VIDEO_EXT = {"webm", "mp4", "mkv", "ogv", "avi", "mpg", "mpeg", "m4v"}
FP_CHUNK = 1 << 20
HEADER = "# RenPy-Vita movie cache 1"
COLUMNS = "# path\tsize\tmtime\tfingerprint\tverdict\tcodec\tWxH\tduration\tsettings\tout_WxH\torigin"
PROFILES = {"baseline": 66, "constrained baseline": 66 | (1 << 9), "main": 77, "high": 100}


def fingerprint(path, size):
    """FNV-1a 64 of the size (8 bytes little-endian), the first MiB and the
    last MiB, no byte twice (movie_fingerprint in assets/movie_convert.c)."""

    h = 14695981039346656037
    mask = (1 << 64) - 1
    for i in range(8):
        h = ((h ^ ((size >> (8 * i)) & 0xFF)) * 1099511628211) & mask
    head = min(size, FP_CHUNK)
    tail_start = size - FP_CHUNK if size > FP_CHUNK and size - FP_CHUNK > head else head
    with open(path, "rb") as f:
        for off, length in ((0, head), (tail_start, size - tail_start)):
            if length <= 0:
                continue
            f.seek(off)
            data = f.read(length)
            if len(data) != length:
                return 0
            for b in data:
                h = ((h ^ b) * 1099511628211) & mask
    return h or 1


def cache_name(game_path):
    """movie_cache_name in assets/movie_convert.c: the converted copy's flat
    file name (the Vita cannot open files nested more than 10 folders below
    ux0:, so the cache does not repeat the game's folders)."""

    h = 14695981039346656037
    for b in game_path.encode("utf-8"):
        h = ((h ^ b) * 1099511628211) & 0xFFFFFFFFFFFFFFFF
    return "%016x.mkv" % h


def fit(w, h, max_w=MAX_W, max_h=MAX_H):
    """movie_fit in assets/movie_convert.c."""

    if w <= 0 or h <= 0:
        return 0, 0
    s = 1.0
    if w > max_w or h > max_h:
        s = min(max_w / w, max_h / h)
    ow, oh = int(w * s + 0.5) & ~1, int(h * s + 0.5) & ~1
    return max(ow, 2), max(oh, 2)


def plays_in_hardware(info):
    """movie_plays_in_hardware in assets/movie_convert.c."""

    def a16(x):
        return (x + 15) & ~15

    base = info.get("profile", -99) & ~(1 << 9)
    w, h = info.get("width", 0), info.get("height", 0)
    return (info.get("codec") == "h264" and base in (66, 77, 100)
            and info.get("pix_fmt") in ("yuv420p", "yuvj420p") and not info.get("interlaced")
            and w > 0 and h > 0 and a16(w) <= 1920 and a16(h) <= 1088 and a16(w) * a16(h) <= 1280 * 720)


def probe(ffprobe, path):
    out = subprocess.run([ffprobe, "-v", "error", "-show_entries",
                          "stream=codec_type,codec_name,width,height,profile,pix_fmt,field_order:format=duration",
                          "-of", "json", path], capture_output=True, text=True, check=True).stdout
    data = json.loads(out)
    video = [s for s in data.get("streams", []) if s.get("codec_type") == "video"]
    info = {"codec": "?", "width": 0, "height": 0, "profile": -99, "pix_fmt": "", "interlaced": False,
            "duration": float(data.get("format", {}).get("duration", 0) or 0),
            "audio": sum(1 for s in data.get("streams", []) if s.get("codec_type") == "audio")}
    if video:
        v = video[0]
        info.update(codec=v.get("codec_name", "?"), width=int(v.get("width", 0)), height=int(v.get("height", 0)),
                    profile=PROFILES.get(str(v.get("profile", "")).lower(), -99), pix_fmt=v.get("pix_fmt", ""),
                    interlaced=v.get("field_order", "progressive") not in ("progressive", "unknown"))
    return info, bool(video)


def find_base(folder):
    """The Ren'Py base dir (holding game/): the folder or its only subfolder."""

    if os.path.isdir(os.path.join(folder, "game")):
        return folder
    subs = [os.path.join(folder, d) for d in os.listdir(folder) if os.path.isdir(os.path.join(folder, d))]
    if len(subs) == 1 and os.path.isdir(os.path.join(subs[0], "game")):
        return subs[0]
    raise SystemExit("%s has no game/ folder: not a Ren'Py game?" % folder)


def walk(game_dir):
    """Movie files under game/, as the Vita lists them (app/movie_prep.c)."""

    found = []

    def rec(d, rel, depth):
        if depth > 12:
            return
        for name in sorted(os.listdir(d)):
            if name.startswith(".") or "\t" in name or "\n" in name:
                continue
            if depth == 0 and name in ("cache", "saves"):
                continue
            p = os.path.join(d, name)
            sub = rel + "/" + name if rel else name
            if os.path.isdir(p):
                rec(p, sub, depth + 1)
            elif os.path.isfile(p) and name.rsplit(".", 1)[-1].lower() in VIDEO_EXT and "." in name:
                found.append(sub)

    rec(game_dir, "", 0)
    return found


def convert(ffmpeg, src, dst, w, h):
    tmp = dst + ".part"
    cmd = [ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-i", src,
           "-map", "0:v:0", "-map", "0:a?", "-c:v", "libx264", "-preset", PRESET, "-crf", str(CRF),
           "-profile:v", "high", "-pix_fmt", "yuv420p", "-vf", "scale=%d:%d:flags=bicubic" % (w, h),
           "-fps_mode", "passthrough", "-c:a", "copy", "-f", "matroska", tmp]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        if os.path.exists(tmp):
            os.remove(tmp)
        return (r.stderr.strip().splitlines() or ["ffmpeg failed"])[-1]
    os.replace(tmp, dst)
    return None


def row(path, size, mtime, fp, verdict, info, out, origin):
    return "\t".join([path, str(size), str(mtime), "%016x" % fp, verdict, info.get("codec", "?") or "-",
                      "%dx%d" % (info.get("width", 0), info.get("height", 0)), "%.3f" % info.get("duration", 0.0),
                      SETTINGS_ID if verdict == "conv" else "-", "%dx%d" % out, origin if verdict == "conv" else "-"])


def earlier_rows(out_dir):
    """movies.txt of an earlier run: {path: its columns}."""
    rows = {}
    try:
        with open(os.path.join(out_dir, "movies.txt"), encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError:
        return rows
    if not lines or lines[0] != HEADER:
        return rows
    for line in lines[1:]:
        cols = line.split("\t")
        if not line.startswith("#") and len(cols) == 11:
            rows[cols[0]] = cols
    return rows


def convert_game(game_dir, out_dir, ffmpeg, ffprobe, report):
    """Converts the movies under game_dir into out_dir (movies.txt, movies/);
    report(line) is told about each one. Returns the counts by verdict."""

    rows, counts = [], {"hw": 0, "conv": 0, "fail": 0, "reused": 0}
    movies = walk(game_dir)
    earlier = earlier_rows(out_dir)
    for i, rel in enumerate(movies, 1):
        src = os.path.join(game_dir, *rel.split("/"))
        st = os.stat(src)
        old = earlier.get(rel)
        made = os.path.join(out_dir, "movies", cache_name(rel))
        if (old is not None and old[1] == str(st.st_size) and old[2] == str(int(st.st_mtime)) and old[4] == "conv"
                and old[8] == SETTINGS_ID and os.path.isfile(made) and os.path.getsize(made) > 0):
            # Converted by an earlier run, from the same file, the same way.
            report("  [%d/%d] %s: converted earlier" % (i, len(movies), rel))
            counts["conv"] += 1
            counts["reused"] += 1
            rows.append("\t".join(old))
            continue
        try:
            info, has_video = probe(ffprobe, src)
        except (subprocess.CalledProcessError, ValueError) as exc:
            info, has_video = {"codec": "?", "duration": 0.0}, False
            report("  [%d/%d] %s: cannot read it (%s)" % (i, len(movies), rel, exc))
        if has_video and plays_in_hardware(info):
            verdict, out = "hw", (0, 0)
            report("  [%d/%d] %s: %s %dx%d plays in hardware as it is" % (i, len(movies), rel, info["codec"],
                                                                        info["width"], info["height"]))
        elif not has_video:
            verdict, out = "fail", (0, 0)
        else:
            out = fit(info["width"], info["height"])
            dst = os.path.join(out_dir, "movies", cache_name(rel))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            report("  [%d/%d] %s: %s %dx%d -> H.264 %dx%d ..." % (i, len(movies), rel, info["codec"], info["width"],
                                                                  info["height"], out[0], out[1]))
            error = convert(ffmpeg, src, dst, out[0], out[1])
            verdict = "fail" if error else "conv"
            if error:
                report("      failed: %s" % error)
        counts[verdict] += 1
        fp = fingerprint(src, st.st_size) if verdict == "conv" else 0
        rows.append(row(rel, st.st_size, int(st.st_mtime), fp, verdict, info, out, "pc"))
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "movies.txt"), "w", encoding="utf-8", newline="\n") as f:
        f.write(HEADER + "\n" + COLUMNS + "\n" + "".join(r + "\n" for r in rows))
    return counts


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("game", nargs="?", help="the game's folder (the one copied to ux0:data/RenPy-Vita/games)")
    ap.add_argument("--out", default="RenPy-Vita-cache", help="where to write <name>/ (default: %(default)s)")
    ap.add_argument("--name", help="the game's folder name on the Vita (default: the folder's name)")
    ap.add_argument("--ffmpeg", default="ffmpeg")
    ap.add_argument("--ffprobe", default="ffprobe")
    args = ap.parse_args(argv)
    interactive = args.game is None
    if interactive:
        # Double-clicked: ask for the folder (dragging it into the window types its path).
        print("RenPy-Vita movie converter")
        args.game = input("Drag the game's folder into this window, then press Enter: ").strip().strip('"').strip("'")
        if not args.game:
            raise SystemExit("No folder given.")

    for tool in (args.ffmpeg, args.ffprobe):
        if shutil.which(tool) is None and not os.path.isfile(tool):
            raise SystemExit("%s not found: install FFmpeg (with ffprobe) or pass --ffmpeg/--ffprobe" % tool)
    folder = os.path.abspath(args.game)
    name = args.name or os.path.basename(folder.rstrip("/\\"))
    game_dir = os.path.join(find_base(folder), "game")
    out_dir = os.path.join(args.out, name)
    print("%s: %d movie files" % (name, len(walk(game_dir))))
    counts = convert_game(game_dir, out_dir, args.ffmpeg, args.ffprobe, print)
    print()
    print("Done: %d converted, %d play on the Vita as they are, %d failed." % (counts["conv"], counts["hw"],
                                                                         counts["fail"]))
    if counts["conv"]:
        print()
        print("To use them on the Vita:")
        print("  1. Copy this folder (with VitaShell over USB or FTP, or with the memory card in a reader):")
        print("       %s" % os.path.abspath(out_dir))
        print("     into ux0:data/RenPy-Vita/cache/ on the Vita, so that it becomes")
        print("       ux0:data/RenPy-Vita/cache/%s/  (with movies.txt and the movies folder inside)" % name)
        print("     The name must be the game's folder name in ux0:data/RenPy-Vita/games/ (use --name if not).")
        print("  2. Start the game from RenPy-Vita: it plays the converted movies.")
        print("     The game's own files are not changed; delete the cache folder to undo.")
    code = 0 if counts["fail"] == 0 else 1
    if interactive:
        input("\nPress Enter to close.")
    return code


if __name__ == "__main__":
    sys.exit(main())
