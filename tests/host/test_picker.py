"""Host tests of the game picker (D-040): exe icons, play time, text, input,
and a rendered frame checked against the owner's mockup colours.

Everything is compiled with the host compiler and ASan/UBSan, the same C the
Vita runs (app/picker_view.c, ui_canvas.c, ui_font.c, exe_icon.c,
playtime.c, game_library.c) with a CPU backend that composites the picker's
textures into a 960x544 image. Set PICKER_PREVIEW_DIR to keep the rendered
PNGs. Skips without a C compiler or FreeType development files.
"""

from __future__ import annotations

import os
import random
import shutil
import struct
import subprocess
import tempfile
import unittest
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
FONTS = os.path.join(ROOT, "assets", "fonts")

DRIVER = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include "app/exe_icon.h"
#include "app/picker_view.h"
#include "app/playtime.h"
#include "app/ui_font.h"
#define STB_IMAGE_WRITE_IMPLEMENTATION
#include "stb_image_write.h"

static UiCanvas *screen;
static int live_textures;
static void *up(void *ctx, const UiCanvas *c) { (void)ctx; UiCanvas *t = ui_canvas_new(c->w, c->h);
    memcpy(t->px, c->px, (size_t)c->w * c->h * 4); live_textures++; return t; }
static void rel(void *ctx, void *t) { (void)ctx; ui_canvas_free(t); live_textures--; }
static void draw(void *ctx, void *tex, int x, int y, int w, int h) { (void)ctx; (void)w; (void)h; UiCanvas *t = tex;
    for (int j = 0; j < t->h; j++) for (int i = 0; i < t->w; i++) { uint8_t *p = t->px + ((size_t)j * t->w + i) * 4;
        if (p[3]) ui_canvas_blend(screen, x + i, y + j, UI_RGBA(p[0], p[1], p[2], p[3]), 1.0f); } }
static void fill(void *ctx, int x, int y, int w, int h, uint32_t c) { (void)ctx;
    for (int j = y; j < y + h; j++) for (int i = x; i < x + w; i++) ui_canvas_blend(screen, i, j, c, 1.0f); }
static void px(int x, int y) { uint8_t *p = screen->px + ((size_t)y * 960 + x) * 4;
    printf("px %d %d %02X%02X%02X\n", x, y, p[0], p[1], p[2]); }

static uint32_t key(char k) {
    switch (k) { case 'd': return PICKER_DOWN; case 'u': return PICKER_UP; case 't': return PICKER_TRIANGLE;
    case 'x': return PICKER_CROSS; case 'o': return PICKER_CIRCLE; case 'r': return PICKER_R; case 'l': return PICKER_L; }
    return 0; }

int main(int argc, char **argv) {
    if (argc >= 3 && strcmp(argv[1], "icon") == 0) {
        uint8_t *p; int w, h;
        if (exe_icon_from_file(argv[2], &p, &w, &h) != 0) { printf("noicon\n"); return 0; }
        printf("icon %d %d %02X%02X%02X%02X %02X\n", w, h, p[0], p[1], p[2], p[3], p[(size_t)(w - 1) * 4 + 3]);
        free(p); return 0;
    }
    if (argc >= 3 && strcmp(argv[1], "playtime") == 0) {
        const char *f = argv[2]; char buf[64];
        printf("get0 %llu\n", (unsigned long long)playtime_get(f, "A Game"));
        printf("add %d\n", playtime_add(f, "A Game", 90));
        printf("add %d\n", playtime_add(f, "Other", 30));
        printf("add %d\n", playtime_add(f, "A Game", 3600));
        printf("tab %d\n", playtime_add(f, "bad\tname", 5));
        printf("get1 %llu %llu\n", (unsigned long long)playtime_get(f, "A Game"),
               (unsigned long long)playtime_get(f, "Other"));
        unsigned long long cases[] = {0, 30, 60, 125, 3600, 3660, 7200 + 420, 36000, 40000};
        for (int i = 0; i < 9; i++) { playtime_format(cases[i], buf, sizeof(buf)); printf("fmt %llu %s\n", cases[i], buf); }
        playtime_session_start(f, "Session", 1);
        sleep(3);
        playtime_session_stop();
        printf("session %llu\n", (unsigned long long)playtime_get(f, "Session"));
        return 0;
    }
    if (argc >= 3 && strcmp(argv[1], "text") == 0) {
        char heavy[512]; snprintf(heavy, sizeof(heavy), "%s/Montserrat-ExtraBold.ttf", argv[2]);
        UiFont *f = ui_font_open(heavy, NULL);
        UiTextStyle st = {20, 1.5f, 1};
        char out[256], lines[3 * 128];
        if (!f) { printf("nofont\n"); return 1; }
        ui_text_fit(f, &st, "A Very Long Visual Novel Title That Will Not Fit", 300, out, sizeof(out));
        printf("fit %d [%s]\n", ui_text_width(f, &st, out), out);
        ui_text_fit(f, &st, "Short", 300, out, sizeof(out));
        printf("short [%s]\n", out);
        int n = ui_text_wrap(f, &st, "one two three four five six seven eight nine ten eleven twelve", 200, 3, lines, 128);
        for (int i = 0; i < n; i++) printf("wrap %d %d [%s]\n", i, ui_text_width(f, &st, lines + i * 128), lines + i * 128);
        printf("caps %d %d\n", ui_text_width(f, &st, "abc"), ui_text_width(f, &st, "ABC"));
        ui_font_close(f);
        return 0;
    }
    if (argc >= 5 && strcmp(argv[1], "picker") == 0) {
        /* picker <library or -> <fonts> <keys> [out.png] */
        char heavy[512], bold[512];
        snprintf(heavy, sizeof(heavy), "%s/Montserrat-ExtraBold.ttf", argv[3]);
        snprintf(bold, sizeof(bold), "%s/Montserrat-Bold.ttf", argv[3]);
        screen = ui_canvas_new(960, 544);
        UiBackend be = {NULL, up, rel, draw, fill};
        PickerPaths pp = {heavy, bold, NULL, "ux0:data/RenPy-Vita/games"};
        PickerView *v = picker_view_new(&be, &pp);
        GameEntry *g = calloc(GAME_LIBRARY_MAX_GAMES, sizeof(GameEntry));
        uint64_t pt[GAME_LIBRARY_MAX_GAMES] = {0};
        int n = strcmp(argv[2], "-") ? game_library_scan(argv[2], g, GAME_LIBRARY_MAX_GAMES) : 0;
        if (n < 0) n = 0;
        pt[0] = 7200;
        picker_view_set_games(v, g, n, pt);
        double now = 0;
        PickerStatus st = {19, 55, 48, 1};
        for (const char *k = argv[4]; *k; k++) {
            PickerAction a;
            if (*k == 'S') { picker_view_set_games(v, g, n, pt); printf("rescan sel %d\n", picker_view_selected(v)); continue; }
            if (*k == 'D') { /* the movie conversion question (D-059) */
                static const char *const opts[] = {"Convert on the Vita", "Play without converting", "Back"};
                picker_view_open_dialog(v, "Convert movies?",
                    "This game has 9 movies (VP9, MPEG-4, 40 s), which the Vita cannot play smoothly. Converting them "
                    "would make the game much smoother.\n"
                    "You can also use your PC to convert these videos much quicker, with prepare-games.bat or prepare-games.sh.",
                    opts, 3);
                picker_view_draw(v, &st); continue; }
            if (*k == 'F') { /* Options > Images: full size chosen for the selected game (D-064) */
                int i = picker_view_selected(v); g[i].full_size_images = !g[i].full_size_images; continue; }
            if (*k == 'W') { /* the full-size question (D-064) */
                static const char *const opts[] = {PICKER_FULL_SIZE_YES, PICKER_FULL_SIZE_NO};
                picker_view_open_dialog(v, PICKER_FULL_SIZE_TITLE, PICKER_FULL_SIZE_BODY, opts, 2);
                picker_view_draw(v, &st); continue; }
            if (*k == 'P') { picker_view_show_progress(v, "Converting movies", "Movie 3 of 9: anim_oliviaintro2.webm",
                    "1 min 10 s of 4 min 12 s done \xC2\xB7 about 9 min left", 0.42); picker_view_draw(v, &st); continue; }
            if (*k == 'H') { /* hold down for 1 s */
                int before = picker_view_selected(v);
                picker_view_input(v, PICKER_DOWN, PICKER_DOWN, now);
                for (int f = 1; f <= 60; f++) picker_view_input(v, 0, PICKER_DOWN, now + f / 60.0);
                now += 2; picker_view_input(v, 0, 0, now);
                printf("held moved %d\n", picker_view_selected(v) - before); continue; }
            a = picker_view_input(v, key(*k), key(*k), now);
            picker_view_input(v, 0, 0, now + 0.01);
            now += 1;
            if (a == PICKER_ACTION_DIALOG) printf("dialog choice %d\n", picker_view_dialog_choice(v));
            else if (a == PICKER_ACTION_CANCEL) printf("progress cancelled\n");
            else if (a) printf("action %d sel %d %s\n", a, picker_view_selected(v), g[picker_view_selected(v)].folder);
            picker_view_draw(v, &st);
        }
        for (int f = 0; f < 8; f++) { memset(screen->px, 0, 960 * 544 * 4); picker_view_draw(v, &st); }
        printf("sel %d count %d\n", picker_view_selected(v), n);
        px(5, 5); px(300, 85); px(600, 100); px(600, 180); px(500, 530); px(700, 400); px(300, 470);
        if (argc > 5) stbi_write_png(argv[5], 960, 544, 4, screen->px, 960 * 4);
        memset(screen->px, 0, 960 * 544 * 4);
        picker_view_draw_starting(v);
        if (argc > 6) stbi_write_png(argv[6], 960, 544, 4, screen->px, 960 * 4);
        if (argc > 7) { /* renpy7.bin's note (R7-3) */
            memset(screen->px, 0, 960 * 544 * 4);
            picker_view_set_starting_note(v, "The first start of a Ren'Py 7 game compiles its scripts for this engine: "
                                             "it can take several minutes, once. Later starts are quick. "
                                             "(prepare-games on a PC does it in seconds.)");
            picker_view_draw_starting(v);
            stbi_write_png(argv[7], 960, 544, 4, screen->px, 960 * 4);
        }
        if (argc > 8) { /* script paging's warning under the note (7cw) */
            memset(screen->px, 0, 960 * 544 * 4);
            picker_view_set_starting_warning(v, "This game requires more RAM than the Vita has. RenPy-Vita will try "
                                                "to go around this limitation, but the game might be slower as a result.");
            picker_view_draw_starting(v);
            stbi_write_png(argv[8], 960, 544, 4, screen->px, 960 * 4);
        }
        picker_view_free(v);
        printf("live textures after free %d\n", live_textures);
        free(g); ui_canvas_free(screen);
        return 0;
    }
    return 2;
}
"""


# ---- synthetic Windows executables ----------------------------------------

def png_bytes(w, h, pixel):
    rows = []
    for y in range(h):
        row = bytearray(b"\0")
        for x in range(w):
            row += bytes(pixel(x, y))
        rows.append(bytes(row))
    raw = b"".join(rows)

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def dib8(w, h, index_of, palette):
    hdr = struct.pack("<IiiHHIIiiII", 40, w, 2 * h, 1, 8, 0, 0, 0, 0, 256, 0)
    pal = b"".join(struct.pack("<BBBB", b, g, r, 0) for (r, g, b) in palette) + b"\0" * 4 * (256 - len(palette))
    xor = b"".join(bytes(index_of(x, h - 1 - y) for x in range(w)) + b"\0" * ((4 - w % 4) % 4) for y in range(h))
    and_stride = ((w + 31) // 32) * 4
    andm = b"\0" * and_stride * h
    return hdr + pal + xor + andm


def dib32_no_alpha(w, h, rgb, transparent_left_half):
    hdr = struct.pack("<IiiHHIIiiII", 40, w, 2 * h, 1, 32, 0, 0, 0, 0, 0, 0)
    xor = b"".join(b"".join(struct.pack("<BBBB", rgb[2], rgb[1], rgb[0], 0) for x in range(w)) for y in range(h))
    and_stride = ((w + 31) // 32) * 4
    rows = []
    for _ in range(h):
        bits = bytearray(and_stride)
        for x in range(w):
            if transparent_left_half and x < w // 2:
                bits[x // 8] |= 0x80 >> (x % 8)
        rows.append(bytes(bits))
    return hdr + xor + b"".join(rows)


def build_rsrc(resources, base_rva):
    """resources: {type: {id: bytes}} -> .rsrc section bytes."""
    types = sorted(resources)
    root_size = 16 + 8 * len(types)
    type_dirs = {t: 16 + 8 * len(resources[t]) for t in types}
    leaves = [(t, i) for t in types for i in sorted(resources[t])]
    off = root_size
    type_off = {}
    for t in types:
        type_off[t] = off
        off += type_dirs[t]
    lang_off = {}
    for leaf in leaves:
        lang_off[leaf] = off
        off += 16 + 8
    entry_off = {}
    for leaf in leaves:
        entry_off[leaf] = off
        off += 16
    data_off = {}
    for leaf in leaves:
        off = (off + 3) & ~3
        data_off[leaf] = off
        off += len(resources[leaf[0]][leaf[1]])
    out = bytearray(off)

    def dir_at(o, entries):
        struct.pack_into("<IIHHHH", out, o, 0, 0, 0, 0, 0, len(entries))
        for k, (name, target) in enumerate(entries):
            struct.pack_into("<II", out, o + 16 + 8 * k, name, target)

    dir_at(0, [(t, 0x80000000 | type_off[t]) for t in types])
    for t in types:
        dir_at(type_off[t], [(i, 0x80000000 | lang_off[(t, i)]) for i in sorted(resources[t])])
    for leaf in leaves:
        dir_at(lang_off[leaf], [(0x409, entry_off[leaf])])
        data = resources[leaf[0]][leaf[1]]
        struct.pack_into("<IIII", out, entry_off[leaf], base_rva + data_off[leaf], len(data), 0, 0)
        out[data_off[leaf]:data_off[leaf] + len(data)] = data
    return bytes(out)


def build_pe(icons):
    """icons: list of (id, width, bits, image bytes) -> PE32 bytes with one
    RT_GROUP_ICON (id 1) listing them."""
    grp = struct.pack("<HHH", 0, 1, len(icons))
    for (iid, w, bits, img) in icons:
        grp += struct.pack("<BBBBHHIH", w if w < 256 else 0, w if w < 256 else 0, 0, 0, 1, bits, len(img), iid)
    rsrc = build_rsrc({3: {iid: img for (iid, _, _, img) in icons}, 14: {1: grp}}, 0x1000)
    raw_size = (len(rsrc) + 0x1FF) & ~0x1FF
    dos = bytearray(64)
    dos[0:2] = b"MZ"
    struct.pack_into("<I", dos, 0x3C, 0x40)
    coff = b"PE\0\0" + struct.pack("<HHIIIHH", 0x14C, 1, 0, 0, 0, 224, 0x102)
    opt = bytearray(224)
    struct.pack_into("<H", opt, 0, 0x10B)
    struct.pack_into("<I", opt, 92, 16)
    struct.pack_into("<II", opt, 96 + 2 * 8, 0x1000, len(rsrc))
    sect = b".rsrc\0\0\0" + struct.pack("<IIIIIIHHI", len(rsrc), 0x1000, raw_size, 0x200, 0, 0, 0, 0, 0x40000040)
    head = bytes(dos) + coff + bytes(opt) + sect
    head += b"\0" * (0x200 - len(head))
    return head + rsrc + b"\0" * (raw_size - len(rsrc))


def write(path, data=b""):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data.encode("utf-8") if isinstance(data, str) else data)


def have_freetype():
    return shutil.which("pkg-config") and subprocess.run(
        ["pkg-config", "--exists", "freetype2"]).returncode == 0


@unittest.skipUnless(shutil.which("cc") and have_freetype(), "no host C compiler or FreeType dev files")
class TestPicker(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="picker-")
        src = os.path.join(cls.tmp, "driver.c")
        cls.exe = os.path.join(cls.tmp, "driver")
        with open(src, "w") as f:
            f.write(DRIVER)
        ft = subprocess.run(["pkg-config", "--cflags", "--libs", "freetype2"], capture_output=True,
                            text=True).stdout.split()
        sources = [os.path.join(ROOT, "app", n) for n in (
            "picker_view.c", "ui_canvas.c", "ui_font.c", "exe_icon.c", "playtime.c", "game_library.c")]
        build = subprocess.run(
            ["cc", "-std=gnu99", "-O1", "-Wall", "-Wextra", "-Werror", "-fsanitize=address,undefined",
             "-fno-omit-frame-pointer", "-I", ROOT, "-I", os.path.join(ROOT, "third_party", "stb"), src]
            + sources + [os.path.join(ROOT, "assets", "stb_image_impl.c"), "-o", cls.exe] + ft
            + ["-lm", "-lpthread", "-lz"],
            capture_output=True, text=True)
        if build.returncode != 0:
            raise AssertionError("driver build failed:\n" + build.stderr)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def run_driver(self, *args):
        r = subprocess.run([self.exe] + list(args), capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("runtime error", r.stderr)
        return r.stdout

    # ---- exe icons ----

    def test_largest_icon_wins_png_and_dib(self):
        png48 = png_bytes(48, 48, lambda x, y: (200, 10, 20, 255 if x >= 2 else 0))
        small = dib8(16, 16, lambda x, y: 1, [(0, 0, 0), (0, 255, 0)])
        path = os.path.join(self.tmp, "Game.exe")
        write(path, build_pe([(1, 16, 8, small), (2, 48, 32, png48)]))
        out = self.run_driver("icon", path)
        self.assertEqual(out.split(), ["icon", "48", "48", "C80A1400", "FF"])

    def test_dib_palette_and_and_mask(self):
        path = os.path.join(self.tmp, "Dib.exe")
        write(path, build_pe([(7, 16, 8, dib8(16, 16, lambda x, y: 1 if y < 8 else 0, [(10, 20, 30), (0, 255, 0)]))]))
        self.assertEqual(self.run_driver("icon", path).split(), ["icon", "16", "16", "00FF00FF", "FF"])
        path = os.path.join(self.tmp, "Dib32.exe")
        write(path, build_pe([(3, 32, 32, dib32_no_alpha(32, 32, (1, 2, 3), True))]))
        # 32 bpp with no alpha: the AND mask decides (left half transparent).
        self.assertEqual(self.run_driver("icon", path).split(), ["icon", "32", "32", "01020300", "FF"])

    def test_broken_files_never_crash(self):
        good = build_pe([(2, 48, 32, png_bytes(48, 48, lambda x, y: (1, 2, 3, 255)))])
        cases = [b"", b"MZ", good[:100], good[:0x200], good[:-40], b"MZ" + b"\xff" * 4000]
        rng = random.Random(1234)
        for _ in range(150):
            b = bytearray(good)
            for _ in range(rng.randint(1, 12)):
                b[rng.randrange(len(b))] = rng.randrange(256)
            cases.append(bytes(b))
        for k, data in enumerate(cases):
            path = os.path.join(self.tmp, "fuzz%d.exe" % k)
            write(path, data)
            out = self.run_driver("icon", path)
            self.assertTrue(out.startswith("icon ") or out.startswith("noicon"), out)
            os.unlink(path)
        self.assertTrue(self.run_driver("icon", os.path.join(self.tmp, "missing.exe")).startswith("noicon"))

    # ---- play time ----

    def test_playtime_store_format_and_session(self):
        f = os.path.join(self.tmp, "playtime.txt")
        out = self.run_driver("playtime", f)
        self.assertIn("get0 0", out)
        self.assertIn("tab -1", out)
        self.assertIn("get1 3690 30", out)
        for want in ("fmt 0 NOT PLAYED YET", "fmt 30 LESS THAN A MINUTE", "fmt 60 1 MINUTE", "fmt 125 2 MINUTES",
                     "fmt 3600 1 HOUR", "fmt 3660 1 HOUR 1 MIN", "fmt 7620 2 HOURS 7 MIN", "fmt 36000 10 HOURS",
                     "fmt 40000 11 HOURS"):
            self.assertIn(want, out)
        session = int(out.split("session ")[1].split()[0])
        self.assertGreaterEqual(session, 2)
        self.assertLessEqual(session, 4)
        with open(f) as fh:
            self.assertEqual(sorted(l.split("\t")[1] for l in fh.read().splitlines()), ["A Game", "Other", "Session"])

    # ---- text ----

    def test_text_fit_wrap_and_uppercase(self):
        out = self.run_driver("text", FONTS)
        fit = [l for l in out.splitlines() if l.startswith("fit ")][0]
        self.assertLessEqual(int(fit.split()[1]), 300)
        self.assertTrue(fit.endswith("…]"), fit)
        self.assertIn("short [Short]", out)
        wraps = [l for l in out.splitlines() if l.startswith("wrap ")]
        self.assertEqual(len(wraps), 3)
        for l in wraps:
            self.assertLessEqual(int(l.split()[2]), 200)
        self.assertTrue(wraps[-1].endswith("…]"), wraps[-1])
        caps = [l for l in out.splitlines() if l.startswith("caps ")][0].split()
        self.assertEqual(caps[1], caps[2])  # uppercase style: "abc" renders as "ABC"

    # ---- picker ----

    def make_library(self):
        lib = os.path.join(self.tmp, "games")
        shutil.rmtree(lib, ignore_errors=True)
        write(lib + "/alpha/game/script.rpyc", b"x" * 1000)
        write(lib + "/alpha/renpy/vc_version.py", "version = '8.3.4.1'\n")
        write(lib + "/alpha/Alpha.exe", build_pe([(2, 48, 32, png_bytes(48, 48, lambda x, y: (250, 0, 0, 255)))]))
        write(lib + "/beta/game/script.rpyc", b"x")
        write(lib + "/beta/renpy/__init__.py", "version_tuple = (7, 4, 11, vc_version)\n")
        write(lib + "/gamma/readme.txt", "x")
        for i in range(6):
            write(lib + "/more%d/game/script.rpyc" % i, b"x")
            write(lib + "/more%d/renpy/vc_version.py" % i, "version = '8.5.0.1'\n")
        return lib

    def test_navigation_and_actions(self):
        lib = self.make_library()
        # Sorted: playable (Alpha, beta: Ren'Py 7.4.11 since R7-5, more0..more5), then gamma (not a game).
        out = self.run_driver("picker", lib, FONTS, "x")
        self.assertIn("action 1 sel 0 alpha", out)  # PLAY
        out = self.run_driver("picker", lib, FONTS, "dx")
        self.assertIn("action 1 sel 1 beta", out)  # a Ren'Py 7 game plays (picker.c routes it to renpy7.bin)
        out = self.run_driver("picker", lib, FONTS, "dddddddd" + "x" + "o")
        self.assertNotIn("action 1", out)  # gamma, not a game: a message, not play
        self.assertIn("sel 8 count 9", out)
        out = self.run_driver("picker", lib, FONTS, "txdtdx")
        self.assertIn("action 2", out)  # Options > Rescan
        self.assertIn("action 6", out)  # Options > Convert movies (D-059)
        out = self.run_driver("picker", lib, FONTS, "tddx")
        self.assertIn("action 7 sel 0 alpha", out)  # Options > Images (D-064), for the selected game
        out = self.run_driver("picker", lib, FONTS, "tdddx")
        self.assertNotIn("action ", out)  # the 4th item is Close: no engine test, no diagnostics (D-074)
        out = self.run_driver("picker", lib, FONTS, "tddddddx")
        self.assertNotIn("action ", out)  # the list stops at Close
        out = self.run_driver("picker", lib, FONTS, "rrrrl")
        self.assertIn("sel 3 count 9", out)  # page down to the end (8), page up 5
        out = self.run_driver("picker", lib, FONTS, "dddS")
        self.assertIn("rescan sel 3", out)  # selection kept across a rescan
        out = self.run_driver("picker", lib, FONTS, "H")
        moved = int(out.split("held moved ")[1].split()[0])
        self.assertGreaterEqual(moved, 5)  # held direction repeats
        self.assertIn("live textures after free 0", out)

    def test_rendered_frame_matches_mockup_colours(self):
        lib = self.make_library()
        keep = os.environ.get("PICKER_PREVIEW_DIR")
        out_png = os.path.join(keep or self.tmp, "picker-list.png")
        start_png = os.path.join(keep or self.tmp, "picker-starting.png")
        start7_png = os.path.join(keep or self.tmp, "picker-starting-renpy7.png")
        warn_png = os.path.join(keep or self.tmp, "picker-starting-paging.png")
        out = self.run_driver("picker", lib, FONTS, "", out_png, start_png, start7_png, warn_png)
        self.assertTrue(os.path.getsize(start7_png) > 5000)
        self.assertGreater(os.path.getsize(warn_png), os.path.getsize(start7_png))
        px = {tuple(map(int, l.split()[1:3])): l.split()[3] for l in out.splitlines() if l.startswith("px ")}
        self.assertEqual(px[(5, 5)], "4F707F")      # background
        self.assertEqual(px[(300, 85)], "FFFFFF")   # list panel
        self.assertEqual(px[(600, 100)], "FAD11D")  # selected row
        self.assertEqual(px[(600, 180)], "EFEFEF")  # other row
        self.assertEqual(px[(500, 530)], "1F1F1F")  # bottom bar
        self.assertEqual(px[(300, 470)], "FFFFFF")  # panel bottom edge inside
        self.assertTrue(os.path.getsize(out_png) > 10000)
        empty = self.run_driver("picker", "-", FONTS, "x", os.path.join(self.tmp, "empty.png"))
        self.assertIn("sel -1 count 0", empty)
        self.assertNotIn("action", empty)

    def test_image_size_option_and_question(self):
        """Options > Images: the label follows the game's choice; the
        full-size question fits its card (D-064)."""
        lib = self.make_library()
        keep = os.environ.get("PICKER_PREVIEW_DIR")
        half_png = os.path.join(keep or self.tmp, "picker-options-half.png")
        full_png = os.path.join(keep or self.tmp, "picker-options-full.png")
        question_png = os.path.join(keep or self.tmp, "picker-full-size-question.png")
        # Options stays open after "t" (no Cross): the frame shows the card.
        self.run_driver("picker", lib, FONTS, "t", half_png)
        self.run_driver("picker", lib, FONTS, "Ft", full_png)
        with open(half_png, "rb") as a, open(full_png, "rb") as b:
            self.assertNotEqual(a.read(), b.read())  # the label differs
        out = self.run_driver("picker", lib, FONTS, "W", question_png)
        self.assertNotIn("action", out)
        self.assertIn("dialog choice 0", self.run_driver("picker", lib, FONTS, "Wx"))   # Load at full size
        self.assertIn("dialog choice 1", self.run_driver("picker", lib, FONTS, "Wdx"))  # Keep half size
        self.assertIn("dialog choice 1", self.run_driver("picker", lib, FONTS, "Wo"))   # Circle: keep
        self.assertIn("live textures after free 0", out)

    def test_movie_dialog_and_progress(self):
        """The movie conversion question and progress card (D-059)."""
        lib = self.make_library()
        keep = os.environ.get("PICKER_PREVIEW_DIR")
        dialog_png = os.path.join(keep or self.tmp, "picker-movies-dialog.png")
        out = self.run_driver("picker", lib, FONTS, "D", dialog_png)
        self.assertNotIn("action", out)
        self.assertTrue(os.path.getsize(dialog_png) > 10000)
        self.assertIn("dialog choice 0", self.run_driver("picker", lib, FONTS, "Dx"))
        self.assertIn("dialog choice 1", self.run_driver("picker", lib, FONTS, "Ddx"))
        self.assertIn("dialog choice 2", self.run_driver("picker", lib, FONTS, "Dddddx"))  # stops at the last
        self.assertIn("dialog choice 2", self.run_driver("picker", lib, FONTS, "Do"))      # Circle: Back
        progress_png = os.path.join(keep or self.tmp, "picker-movies-progress.png")
        out = self.run_driver("picker", lib, FONTS, "P", progress_png)
        self.assertNotIn("action", out)
        self.assertIn("progress cancelled", self.run_driver("picker", lib, FONTS, "Pxo"))
        self.assertIn("live textures after free 0", out)


if __name__ == "__main__":
    unittest.main()
