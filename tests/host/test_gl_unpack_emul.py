"""Host test of the bridge's pixel-unpack emulation (renderer/vitagl/gl_unpack_emul.c).

The emulation is compiled with the host compiler against stub GL functions
that record what "VitaGL" would receive. The cases mirror Ren'Py's
GLTexture.load_gltexture / load_gltexture_premultiplied upload sequence
(TEST_REPORT 7ap): glGenBuffers -> glBindBuffer(GL_PIXEL_UNPACK_BUFFER) ->
glBufferData(h * pitch, pixels) -> glPixelStorei(GL_UNPACK_ROW_LENGTH,
pitch / 4) -> glTexImage2D(..., offset 0) -> [glUnmapBuffer] ->
glDeleteBuffers. Nothing here needs VitaSDK; the test skips without a C
compiler.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))

DRIVER = r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdarg.h>

typedef unsigned int GLenum;
typedef unsigned int GLuint;
typedef int GLint;
typedef int GLsizei;
typedef unsigned char GLboolean;
typedef void GLvoid;
#define GL_FALSE 0
#define GL_TRUE 1
#define GL_TEXTURE_2D 0x0DE1
#define GL_UNSIGNED_BYTE 0x1401
#define GL_UNSIGNED_SHORT_4_4_4_4 0x8033
#define GL_UNSIGNED_SHORT_5_5_5_1 0x8034
#define GL_UNSIGNED_SHORT_5_6_5 0x8363
#define GL_FLOAT 0x1406
#define GL_RGBA 0x1908
#define GL_RGB 0x1907
#define GL_BGRA 0x80E1
#define GL_BGR 0x80E0
#define GL_RG 0x8227
#define GL_RED 0x1903
#define GL_ALPHA 0x1906
#define GL_LUMINANCE 0x1909
#define GL_LUMINANCE_ALPHA 0x190A
#define GL_ARRAY_BUFFER 0x8892
#define GL_STATIC_DRAW 0x88E4
#define GL_UNPACK_ROW_LENGTH 0x0CF2
#define GL_UNPACK_ALIGNMENT 0x0CF5
#define GL_PACK_ALIGNMENT 0x0D05
#define GL_VIEWPORT 0x0BA2
#define GL_UNPACK_EMUL_HOST_TEST 1

/* ---- stub "VitaGL": records what it receives ---- */
static int n_tex, n_sub, n_bind, n_data, n_subdata, n_unmap, n_delete, n_store, n_get, n_log;
static unsigned char last_px[4096];
static size_t last_px_len;
static int last_w, last_h, last_xoff, last_yoff, last_null;
static GLenum last_bind_target, last_store_pname;
static GLuint last_bind_name, last_delete[4];
static int last_delete_n;

static void record(GLsizei w, GLsizei h, GLenum format, GLenum type, const void *px)
{
    size_t bpp = (format == GL_RGBA || format == GL_BGRA) ? 4 : (format == GL_RGB || format == GL_BGR) ? 3 :
                 (type != GL_UNSIGNED_BYTE) ? 2 : (format == GL_RG || format == GL_LUMINANCE_ALPHA) ? 2 : 1;
    last_w = w; last_h = h;
    last_null = px == NULL;
    last_px_len = 0;
    if (px && type != GL_FLOAT) {               /* VitaGL reads tight rows */
        last_px_len = (size_t)w * (size_t)h * bpp;
        memcpy(last_px, px, last_px_len);
    }
}
void glTexImage2D(GLenum t, GLint l, GLint i, GLsizei w, GLsizei h, GLint b, GLenum f, GLenum ty, const GLvoid *p)
{ (void)t; (void)l; (void)i; (void)b; n_tex++; record(w, h, f, ty, p); }
void glTexSubImage2D(GLenum t, GLint l, GLint x, GLint y, GLsizei w, GLsizei h, GLenum f, GLenum ty, const GLvoid *p)
{ (void)t; (void)l; n_sub++; last_xoff = x; last_yoff = y; record(w, h, f, ty, p); }
void glBindBuffer(GLenum t, GLuint b) { n_bind++; last_bind_target = t; last_bind_name = b; }
void glBufferData(GLenum t, GLsizei s, const GLvoid *d, GLenum u) { (void)t; (void)s; (void)d; (void)u; n_data++; }
void glBufferSubData(GLenum t, intptr_t o, intptr_t s, const void *d) { (void)t; (void)o; (void)s; (void)d; n_subdata++; }
GLboolean glUnmapBuffer(GLenum t) { (void)t; n_unmap++; return GL_TRUE; }
void glDeleteBuffers(GLsizei n, const GLuint *ids)
{ n_delete++; last_delete_n = n; for (int i = 0; i < n && i < 4; i++) last_delete[i] = ids[i]; }
void glPixelStorei(GLenum p, GLint v) { (void)v; n_store++; last_store_pname = p; }
void glGetIntegerv(GLenum p, GLint *d) { (void)p; n_get++; if (d) *d = 1234; }
void platform_log(const char *fmt, ...)
{ va_list ap; va_start(ap, fmt); printf("log: "); vprintf(fmt, ap); printf("\n"); va_end(ap); n_log++; }

#include "renderer/vitagl/gl_unpack_emul.c"

static int failures;
#define CHECK(cond) do { if (!(cond)) { printf("FAIL %s:%d %s\n", __func__, __LINE__, #cond); failures++; } } while (0)

typedef void (*bind_fn)(GLenum, GLuint);

/* 3x2 RGBA surface with pitch 5 px (a subsurface): pixel (x,y) = {x,y,7,255}. */
static void make_surface(unsigned char *s, int w, int h, int pitch_px)
{
    memset(s, 0xEE, (size_t)pitch_px * 4 * h);
    for (int y = 0; y < h; y++)
        for (int x = 0; x < w; x++) {
            unsigned char *p = s + (y * pitch_px + x) * 4;
            p[0] = (unsigned char)x; p[1] = (unsigned char)y; p[2] = 7; p[3] = 255;
        }
}
static int is_tight(int w, int h)
{
    if (last_px_len != (size_t)w * h * 4) return 0;
    for (int y = 0; y < h; y++)
        for (int x = 0; x < w; x++) {
            unsigned char *p = last_px + (y * w + x) * 4;
            if (p[0] != x || p[1] != y || p[2] != 7 || p[3] != 255) return 0;
        }
    return 1;
}

/* The exact Ren'Py load_gltexture sequence, through the override table. */
static void renpy_pbo_upload(void)
{
    unsigned char surf[5 * 4 * 2];
    void (*bind)(GLenum, GLuint) = unpack_emul_override("glBindBuffer");
    void (*data)(GLenum, intptr_t, const void *, GLenum) = unpack_emul_override("glBufferData");
    void (*store)(GLenum, GLint) = unpack_emul_override("glPixelStorei");
    void (*tex)(GLenum, GLint, GLint, GLsizei, GLsizei, GLint, GLenum, GLenum, const void *) = unpack_emul_override("glTexImage2D");
    GLboolean (*unmap)(GLenum) = unpack_emul_override("glUnmapBuffer");
    void (*del)(GLsizei, const GLuint *) = unpack_emul_override("glDeleteBuffers");
    GLuint name = 0x82001000u;

    make_surface(surf, 3, 2, 5);
    n_tex = n_bind = n_data = n_store = n_unmap = n_delete = 0;
    bind(GL_PIXEL_UNPACK_BUFFER, name);
    data(GL_PIXEL_UNPACK_BUFFER, sizeof(surf), surf, GL_STATIC_DRAW);
    memset(surf, 0, sizeof(surf));            /* GL semantics: data was copied */
    store(GL_UNPACK_ROW_LENGTH, 5);
    tex(GL_TEXTURE_2D, 0, GL_RGBA, 3, 2, 0, GL_RGBA, GL_UNSIGNED_BYTE, (void *)0);
    CHECK(unmap(GL_PIXEL_UNPACK_BUFFER) == GL_FALSE);
    del(1, &name);

    CHECK(n_tex == 1 && !last_null && last_w == 3 && last_h == 2);
    CHECK(is_tight(3, 2));
    CHECK(n_bind == 0 && n_data == 0 && n_store == 0 && n_unmap == 0); /* none reached VitaGL */
    CHECK(n_delete == 1 && last_delete_n == 1 && last_delete[0] == name);
    CHECK(g_bound == 0 && store_find(name) == NULL);
    printf("PASS renpy_pbo_upload\n");
}

/* Non-PBO branch (renpy.emscripten / angle): client pointer + ROW_LENGTH. */
static void client_pointer_row_length(void)
{
    unsigned char surf[5 * 4 * 2];
    make_surface(surf, 3, 2, 5);
    n_tex = 0;
    unpack_emul_glPixelStorei(GL_UNPACK_ROW_LENGTH, 5);
    unpack_emul_glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, 3, 2, 0, GL_RGBA, GL_UNSIGNED_BYTE, surf);
    CHECK(n_tex == 1 && is_tight(3, 2));
    /* Tight rows go straight through, no copy. */
    unpack_emul_glPixelStorei(GL_UNPACK_ROW_LENGTH, 3);
    make_surface(surf, 3, 2, 3);
    unpack_emul_glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, 3, 2, 0, GL_RGBA, GL_UNSIGNED_BYTE, surf);
    CHECK(n_tex == 2 && is_tight(3, 2));
    unpack_emul_glPixelStorei(GL_UNPACK_ROW_LENGTH, 0);
    printf("PASS client_pointer_row_length\n");
}

/* Sub-image from a PBO at a non-zero offset, with ROW_LENGTH. */
static void sub_image_offset(void)
{
    unsigned char buf[16 + 5 * 4 * 2];
    GLuint name = 77;
    make_surface(buf + 16, 3, 2, 5);
    n_sub = 0;
    unpack_emul_glBindBuffer(GL_PIXEL_UNPACK_BUFFER, name);
    unpack_emul_glBufferData(GL_PIXEL_UNPACK_BUFFER, sizeof(buf), buf, GL_STATIC_DRAW);
    unpack_emul_glPixelStorei(GL_UNPACK_ROW_LENGTH, 5);
    unpack_emul_glTexSubImage2D(GL_TEXTURE_2D, 0, 4, 6, 3, 2, GL_RGBA, GL_UNSIGNED_BYTE, (void *)16);
    CHECK(n_sub == 1 && last_xoff == 4 && last_yoff == 6 && is_tight(3, 2));
    /* glBufferSubData refreshes the copy. */
    unsigned char red[4] = {9, 9, 9, 9};
    unpack_emul_glBufferSubData(GL_PIXEL_UNPACK_BUFFER, 16, 4, red);
    unpack_emul_glTexSubImage2D(GL_TEXTURE_2D, 0, 0, 0, 1, 1, GL_RGBA, GL_UNSIGNED_BYTE, (void *)16);
    CHECK(n_sub == 2 && last_px_len == 4 && last_px[0] == 9);
    unpack_emul_glDeleteBuffers(1, &name);
    unpack_emul_glPixelStorei(GL_UNPACK_ROW_LENGTH, 0);
    printf("PASS sub_image_offset\n");
}

/* Reads past the end of the buffer are dropped, not passed to VitaGL. */
static void out_of_bounds_dropped(void)
{
    unsigned char small[8] = {0};
    GLuint name = 78;
    n_tex = 0;
    unpack_emul_glBindBuffer(GL_PIXEL_UNPACK_BUFFER, name);
    unpack_emul_glBufferData(GL_PIXEL_UNPACK_BUFFER, sizeof(small), small, GL_STATIC_DRAW);
    unpack_emul_glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, 3, 2, 0, GL_RGBA, GL_UNSIGNED_BYTE, (void *)0);
    unpack_emul_glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, 1, 1, 0, GL_RGBA, GL_UNSIGNED_BYTE, (void *)100);
    CHECK(n_tex == 0);
    unpack_emul_glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, 2, 1, 0, GL_RGBA, GL_UNSIGNED_BYTE, (void *)0);
    CHECK(n_tex == 1 && last_px_len == 8);
    /* A row length shorter than the width is invalid. */
    unpack_emul_glPixelStorei(GL_UNPACK_ROW_LENGTH, 1);
    unpack_emul_glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, 2, 1, 0, GL_RGBA, GL_UNSIGNED_BYTE, (void *)0);
    CHECK(n_tex == 1);
    unpack_emul_glPixelStorei(GL_UNPACK_ROW_LENGTH, 0);
    unpack_emul_glDeleteBuffers(1, &name);
    /* Bound name that never got data. */
    unpack_emul_glBindBuffer(GL_PIXEL_UNPACK_BUFFER, 79);
    unpack_emul_glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, 1, 1, 0, GL_RGBA, GL_UNSIGNED_BYTE, (void *)0);
    CHECK(n_tex == 1);
    unpack_emul_glBindBuffer(GL_PIXEL_UNPACK_BUFFER, 0);
    printf("PASS out_of_bounds_dropped\n");
}

/* UNPACK_ALIGNMENT: GL pads 3-byte RGB rows of width 5 (15 bytes) to 16. */
static void alignment_repack(void)
{
    unsigned char src[16 * 2];
    for (int i = 0; i < 32; i++) src[i] = (unsigned char)i;
    n_tex = 0;
    unpack_emul_glTexImage2D(GL_TEXTURE_2D, 0, GL_RGB, 5, 2, 0, GL_RGB, GL_UNSIGNED_BYTE, src);
    CHECK(n_tex == 1 && last_px_len == 30 && last_px[15] == 16 && last_px[29] == 30);
    unpack_emul_glPixelStorei(GL_UNPACK_ALIGNMENT, 1);
    unpack_emul_glTexImage2D(GL_TEXTURE_2D, 0, GL_RGB, 5, 2, 0, GL_RGB, GL_UNSIGNED_BYTE, src);
    CHECK(n_tex == 2 && last_px[15] == 15);
    GLint v = 0;
    unpack_emul_glGetIntegerv(GL_UNPACK_ALIGNMENT, &v);
    CHECK(v == 1);
    unpack_emul_glPixelStorei(GL_UNPACK_ALIGNMENT, 4);
    printf("PASS alignment_repack\n");
}

/* Everything that is not the pixel-unpack path goes to VitaGL untouched. */
static void passthrough(void)
{
    GLuint ids[2] = {5, 6};
    GLint v = 0;
    n_bind = n_data = n_subdata = n_unmap = n_delete = n_store = n_get = n_tex = 0;
    unpack_emul_glBindBuffer(GL_ARRAY_BUFFER, 5);
    CHECK(n_bind == 1 && last_bind_target == GL_ARRAY_BUFFER && last_bind_name == 5);
    unpack_emul_glBufferData(GL_ARRAY_BUFFER, 16, ids, GL_STATIC_DRAW);
    unpack_emul_glBufferSubData(GL_ARRAY_BUFFER, 0, 4, ids);
    CHECK(n_data == 1 && n_subdata == 1);
    CHECK(unpack_emul_glUnmapBuffer(GL_ARRAY_BUFFER) == GL_TRUE && n_unmap == 1);
    unpack_emul_glDeleteBuffers(2, ids);
    CHECK(n_delete == 1 && last_delete_n == 2);
    unpack_emul_glPixelStorei(GL_PACK_ALIGNMENT, 4);
    CHECK(n_store == 1 && last_store_pname == GL_PACK_ALIGNMENT);
    unpack_emul_glGetIntegerv(GL_VIEWPORT, &v);
    CHECK(n_get == 1 && v == 1234);
    unpack_emul_glGetIntegerv(GL_PIXEL_UNPACK_BUFFER_BINDING, &v);
    CHECK(n_get == 1 && v == 0);
    /* Allocation-only uploads stay NULL. */
    unpack_emul_glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, 64, 64, 0, GL_RGBA, GL_UNSIGNED_BYTE, NULL);
    CHECK(n_tex == 1 && last_null);
    CHECK(unpack_emul_override("glDrawArrays") == NULL);
    CHECK(unpack_emul_override("glTexSubImage2DEXT") == (void *)unpack_emul_glTexSubImage2D);
    printf("PASS passthrough\n");
}

/* Slots are reused after delete; a 9th live buffer is refused with a log. */
static void slot_limit(void)
{
    unsigned char b[4] = {1, 2, 3, 4};
    for (GLuint name = 100; name < 100 + UNPACK_EMUL_MAX; name++) {
        unpack_emul_glBindBuffer(GL_PIXEL_UNPACK_BUFFER, name);
        unpack_emul_glBufferData(GL_PIXEL_UNPACK_BUFFER, 4, b, GL_STATIC_DRAW);
    }
    int logs = n_log;
    unpack_emul_glBindBuffer(GL_PIXEL_UNPACK_BUFFER, 200);
    unpack_emul_glBufferData(GL_PIXEL_UNPACK_BUFFER, 4, b, GL_STATIC_DRAW);
    CHECK(n_log == logs + 1 && store_find(200) == NULL);
    for (GLuint name = 100; name < 100 + UNPACK_EMUL_MAX; name++)
        unpack_emul_glDeleteBuffers(1, &name);
    unpack_emul_glBindBuffer(GL_PIXEL_UNPACK_BUFFER, 200);
    unpack_emul_glBufferData(GL_PIXEL_UNPACK_BUFFER, 4, b, GL_STATIC_DRAW);
    CHECK(store_find(200) != NULL);
    GLuint n200 = 200;
    unpack_emul_glDeleteBuffers(1, &n200);
    printf("PASS slot_limit\n");
}

/* Large blocks are reused (7bl): the same block comes back for the next
 * request that fits, sizes round up to 1 MiB, the cache stays under its cap,
 * and small blocks are plain malloc. */
static void bigbuf_reuse(void)
{
    size_t start = bigbuf_cached_bytes();
    void *a = bigbuf_get(8294400);          /* 1920x1080x4 */
    CHECK(a != NULL);
    CHECK(bigbuf_cached_bytes() == start + 8u * 1048576u);
    bigbuf_put(a);
    void *b = bigbuf_get(8000000);          /* a slightly smaller image */
    CHECK(b == a);
    void *c = bigbuf_get(8294400);          /* a is in use: a second block */
    CHECK(c != NULL && c != a);
    bigbuf_put(b);
    bigbuf_put(c);
    CHECK(bigbuf_cached_bytes() == start + 16u * 1048576u);
    void *d = bigbuf_get(9000000);          /* 2000x1125x4: drops the idle 8 MiB ones */
    CHECK(d != NULL && d != a && d != c);
    CHECK(bigbuf_cached_bytes() == start + 9u * 1048576u);
    bigbuf_put(d);
    void *big[8];
    for (int i = 0; i < 8; i++) big[i] = bigbuf_get(9000000); /* past the cap: untracked, freed on put */
    CHECK(bigbuf_cached_bytes() <= BIGBUF_CACHE_MAX);
    for (int i = 0; i < 8; i++) { CHECK(big[i] != NULL); bigbuf_put(big[i]); }
    void *small = bigbuf_get(1000);
    CHECK(small != NULL);
    size_t before = bigbuf_cached_bytes();
    bigbuf_put(small);
    CHECK(bigbuf_cached_bytes() == before);
    printf("PASS bigbuf_reuse\n");
}

int main(void)
{
    renpy_pbo_upload();
    client_pointer_row_length();
    sub_image_offset();
    out_of_bounds_dropped();
    alignment_repack();
    passthrough();
    slot_limit();
    bigbuf_reuse();
    printf(failures ? "FAILURES %d\n" : "ALL OK\n", failures);
    return failures != 0;
}
"""

CASES = [
    "renpy_pbo_upload",
    "client_pointer_row_length",
    "sub_image_offset",
    "out_of_bounds_dropped",
    "alignment_repack",
    "passthrough",
    "slot_limit",
    "bigbuf_reuse",
]


@unittest.skipUnless(shutil.which("cc"), "no host C compiler")
class TestGlUnpackEmulation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="unpack-emul-")
        src = os.path.join(cls.tmp, "driver.c")
        cls.exe = os.path.join(cls.tmp, "driver")
        with open(src, "w") as f:
            f.write(DRIVER)
        build = subprocess.run(
            ["cc", "-std=c99", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function",
             "-fsanitize=address,undefined", "-fno-omit-frame-pointer",
             "-I", ROOT, src, "-o", cls.exe],
            capture_output=True, text=True)
        if build.returncode != 0:
            raise AssertionError("driver build failed:\n" + build.stderr)
        cls.run_result = subprocess.run([cls.exe], capture_output=True, text=True, timeout=60)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_all_cases_pass(self):
        out = self.run_result.stdout + self.run_result.stderr
        self.assertEqual(self.run_result.returncode, 0, out)
        for case in CASES:
            self.assertIn("PASS " + case, out)
        self.assertIn("ALL OK", out)
        driver_failures = [l for l in out.splitlines() if l.startswith("FAIL ")]
        self.assertEqual(driver_failures, [], out)

    def test_diagnostics_are_logged_once(self):
        out = self.run_result.stdout
        self.assertEqual(out.count("pixel-unpack buffers emulated in RAM"), 1, out)
        self.assertEqual(out.count("glbridge: repacking"), 1, out)


if __name__ == "__main__":
    unittest.main()
