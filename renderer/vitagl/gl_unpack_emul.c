/*
 * Pixel-unpack emulation for the SDL GL bridge; see gl_unpack_emul.h and
 * TEST_REPORT 7ap.
 *
 * GL state kept here instead of in VitaGL:
 *   - GL_PIXEL_UNPACK_BUFFER binding and the contents of those buffers
 *     (RAM copies, keyed by the VitaGL buffer name from glGenBuffers);
 *   - GL_UNPACK_ROW_LENGTH and GL_UNPACK_ALIGNMENT (VitaGL ignores the first
 *     in glTexImage2D and rejects the second).
 * VitaGL's own GL_UNPACK_ROW_LENGTH therefore stays 0, and every upload that
 * reaches it is tightly packed client memory, which is the one layout both
 * its glTexImage2D and glTexSubImage2D handle.
 *
 * Ren'Py drives GL from one thread, so there is no locking.
 */
#include "renderer/vitagl/gl_unpack_emul.h"

#ifndef GL_UNPACK_EMUL_HOST_TEST
#include "platform/platform.h"
#endif

#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#define UNPACK_EMUL_MAX 8

typedef struct {
    GLuint name; /* 0 = free slot */
    unsigned char *data;
    size_t size;
} unpack_store;

static unpack_store g_store[UNPACK_EMUL_MAX];
static GLuint g_bound;       /* GL_PIXEL_UNPACK_BUFFER binding */
static GLint g_row_length;   /* GL_UNPACK_ROW_LENGTH */
static GLint g_alignment = 4; /* GL_UNPACK_ALIGNMENT */
static int g_logged_pbo, g_logged_repack, g_logged_unknown;
unsigned long unpack_emul_uploads; /* texture uploads with pixels, for the bridge's frame log */

/* ---- Reusable large buffers (see gl_unpack_emul.h) ---- */

#define BIGBUF_SLOTS 8
#define BIGBUF_ROUND (1u << 20)

typedef struct {
    void *p;
    size_t cap;
    int used;
} bigbuf_slot;

static bigbuf_slot g_bigbuf[BIGBUF_SLOTS];

size_t bigbuf_cached_bytes(void)
{
    size_t total = 0;
    int i;

    for (i = 0; i < BIGBUF_SLOTS; i++) {
        total += g_bigbuf[i].cap;
    }
    return total;
}

void *bigbuf_get(size_t size)
{
    bigbuf_slot *best = NULL, *empty = NULL;
    size_t cap;
    void *p;
    int i;

    if (size < BIGBUF_MIN) {
        return malloc(size ? size : 1);
    }
    for (i = 0; i < BIGBUF_SLOTS; i++) {
        bigbuf_slot *b = &g_bigbuf[i];

        if (b->p == NULL) {
            if (empty == NULL) {
                empty = b;
            }
        } else if (!b->used && b->cap >= size && (best == NULL || b->cap < best->cap)) {
            best = b;
        }
    }
    if (best != NULL) {
        best->used = 1;
        return best->p;
    }
    cap = (size + BIGBUF_ROUND - 1) / BIGBUF_ROUND * BIGBUF_ROUND;
    /* No cached block fits: drop the idle ones that are too small, so the
     * cache converges on the sizes in use instead of collecting them. */
    for (i = 0; i < BIGBUF_SLOTS; i++) {
        bigbuf_slot *b = &g_bigbuf[i];

        if (b->p != NULL && !b->used && b->cap < size) {
            free(b->p);
            b->p = NULL;
            b->cap = 0;
            if (empty == NULL) {
                empty = b;
            }
        }
    }
    p = malloc(cap);
    if (p == NULL) {
        return NULL;
    }
    if (empty != NULL && bigbuf_cached_bytes() + cap <= BIGBUF_CACHE_MAX) {
        empty->p = p;
        empty->cap = cap;
        empty->used = 1;
    }
    return p;
}

void bigbuf_put(void *p)
{
    int i;

    if (p == NULL) {
        return;
    }
    for (i = 0; i < BIGBUF_SLOTS; i++) {
        if (g_bigbuf[i].p == p) {
            g_bigbuf[i].used = 0;
            return;
        }
    }
    free(p);
}

static unpack_store *store_find(GLuint name)
{
    int i;

    if (name == 0) {
        return NULL;
    }
    for (i = 0; i < UNPACK_EMUL_MAX; i++) {
        if (g_store[i].name == name) {
            return &g_store[i];
        }
    }
    return NULL;
}

static unpack_store *store_get(GLuint name)
{
    unpack_store *slot = store_find(name);
    int i;

    for (i = 0; slot == NULL && i < UNPACK_EMUL_MAX; i++) {
        if (g_store[i].name == 0) {
            slot = &g_store[i];
            slot->name = name;
            slot->data = NULL;
            slot->size = 0;
        }
    }
    return slot;
}

void unpack_emul_glBindBuffer(GLenum target, GLuint buffer)
{
    if (target == GL_PIXEL_UNPACK_BUFFER) {
        g_bound = buffer;
        return;
    }
    glBindBuffer(target, buffer);
}

void unpack_emul_glBufferData(GLenum target, intptr_t size, const void *data, GLenum usage)
{
    unpack_store *slot;
    unsigned char *copy = NULL;

    if (target != GL_PIXEL_UNPACK_BUFFER) {
        glBufferData(target, size, data, usage);
        return;
    }
    if (g_bound == 0 || size < 0) {
        platform_log("glbridge: pixel-unpack glBufferData with %s; ignored",
                     g_bound == 0 ? "no buffer bound" : "a negative size");
        return;
    }
    slot = store_get(g_bound);
    if (slot == NULL) {
        platform_log("glbridge: FAIL more than %d pixel-unpack buffers", UNPACK_EMUL_MAX);
        return;
    }
    if (size > 0) {
        copy = (unsigned char *)bigbuf_get((size_t)size);
        if (copy == NULL) {
            platform_log("glbridge: FAIL out of memory for a %ld-byte pixel-unpack buffer", (long)size);
            return;
        }
        if (data != NULL) {
            memcpy(copy, data, (size_t)size);
        } else {
            memset(copy, 0, (size_t)size);
        }
    }
    bigbuf_put(slot->data);
    slot->data = copy;
    slot->size = (size_t)size;
}

void unpack_emul_glBufferSubData(GLenum target, intptr_t offset, intptr_t size, const void *data)
{
    unpack_store *slot;

    if (target != GL_PIXEL_UNPACK_BUFFER) {
        glBufferSubData(target, offset, size, data);
        return;
    }
    slot = store_find(g_bound);
    if (slot == NULL || offset < 0 || size < 0 || (size_t)offset > slot->size ||
        (size_t)size > slot->size - (size_t)offset || (size > 0 && data == NULL)) {
        platform_log("glbridge: pixel-unpack glBufferSubData out of range; ignored");
        return;
    }
    if (size > 0) {
        memcpy(slot->data + offset, data, (size_t)size);
    }
}

GLboolean unpack_emul_glUnmapBuffer(GLenum target)
{
    /* Nothing is ever mapped (Ren'Py calls this after glTexImage2D without a
     * map; desktop GL answers GL_INVALID_OPERATION, which it ignores). */
    if (target == GL_PIXEL_UNPACK_BUFFER) {
        return GL_FALSE;
    }
    return glUnmapBuffer(target);
}

void unpack_emul_glDeleteBuffers(GLsizei n, const GLuint *ids)
{
    GLsizei i;

    for (i = 0; ids != NULL && i < n; i++) {
        unpack_store *slot = store_find(ids[i]);

        if (slot != NULL) {
            bigbuf_put(slot->data);
            memset(slot, 0, sizeof(*slot));
        }
        if (ids[i] != 0 && ids[i] == g_bound) {
            g_bound = 0;
        }
    }
    /* The names came from VitaGL's glGenBuffers; it frees its own objects. */
    glDeleteBuffers(n, ids);
}

void unpack_emul_glPixelStorei(GLenum pname, GLint param)
{
    switch (pname) {
    case GL_UNPACK_ROW_LENGTH:
        if (param >= 0) {
            g_row_length = param;
        }
        return;
    case GL_UNPACK_ALIGNMENT:
        if (param == 1 || param == 2 || param == 4 || param == 8) {
            g_alignment = param;
        }
        return;
    default:
        glPixelStorei(pname, param);
    }
}

void unpack_emul_glGetIntegerv(GLenum pname, GLint *data)
{
    if (data == NULL) {
        glGetIntegerv(pname, data);
        return;
    }
    switch (pname) {
    case GL_PIXEL_UNPACK_BUFFER_BINDING:
        *data = (GLint)g_bound;
        return;
    case GL_UNPACK_ROW_LENGTH:
        *data = g_row_length;
        return;
    case GL_UNPACK_ALIGNMENT:
        *data = g_alignment;
        return;
    default:
        glGetIntegerv(pname, data);
    }
}

/* Bytes per pixel of client data, 0 when the pair is not one we know. */
static unsigned bytes_per_pixel(GLenum format, GLenum type)
{
    if (type == GL_UNSIGNED_SHORT_5_6_5 || type == GL_UNSIGNED_SHORT_4_4_4_4 || type == GL_UNSIGNED_SHORT_5_5_5_1) {
        return 2;
    }
    if (type != GL_UNSIGNED_BYTE) {
        return 0;
    }
    switch (format) {
    case GL_RGBA:
    case GL_BGRA:
        return 4;
    case GL_RGB:
    case GL_BGR:
        return 3;
    case GL_LUMINANCE_ALPHA:
    case GL_RG:
        return 2;
    case GL_LUMINANCE:
    case GL_ALPHA:
    case GL_RED:
        return 1;
    default:
        return 0;
    }
}

/*
 * Turns an upload's (pixels, layout state) into tightly packed client memory.
 * Returns 0 and sets *out (and *scratch when a repacked copy was allocated,
 * which the caller frees), or -1 when the upload must be dropped.
 */
static int resolve_upload(const char *what, GLsizei width, GLsizei height, GLenum format, GLenum type,
                          const void *pixels, const void **out, unsigned char **scratch)
{
    const unsigned char *src = (const unsigned char *)pixels;
    size_t limit = 0;
    unsigned bpp;
    uint64_t row_px, stride, tight, needed;
    GLsizei y;

    *out = pixels;
    *scratch = NULL;

    if (g_bound != 0) {
        unpack_store *slot = store_find(g_bound);
        uintptr_t offset = (uintptr_t)pixels;

        if (slot == NULL || slot->data == NULL || offset > slot->size) {
            platform_log("glbridge: FAIL %s from pixel-unpack buffer 0x%08x at offset %lu: buffer %s; dropped", what,
                         (unsigned)g_bound, (unsigned long)offset, slot == NULL || slot->data == NULL ? "has no data" : "too small");
            return -1;
        }
        src = slot->data + offset;
        limit = slot->size - offset;
        if (!g_logged_pbo) {
            g_logged_pbo = 1;
            platform_log("glbridge: pixel-unpack buffers emulated in RAM (VitaGL has none); first %s %dx%d", what,
                         (int)width, (int)height);
        }
    }
    *out = src;
    if (src == NULL || width <= 0 || height <= 0) {
        return 0; /* allocation only, or an error VitaGL reports itself */
    }

    bpp = bytes_per_pixel(format, type);
    if (bpp == 0) {
        if ((g_row_length != 0 || g_bound != 0) && !g_logged_unknown) {
            g_logged_unknown = 1;
            platform_log("glbridge: %s format 0x%04x type 0x%04x passed through without layout checks", what,
                         (unsigned)format, (unsigned)type);
        }
        return 0;
    }
    row_px = g_row_length > 0 ? (uint64_t)g_row_length : (uint64_t)width;
    tight = (uint64_t)width * bpp;
    stride = row_px * bpp;
    stride = (stride + (uint64_t)g_alignment - 1) / (uint64_t)g_alignment * (uint64_t)g_alignment;
    needed = (uint64_t)(height - 1) * stride + tight;

    if (g_bound != 0 && needed > limit) {
        platform_log("glbridge: FAIL %s %dx%d needs %llu bytes, pixel-unpack buffer has %lu; dropped", what,
                     (int)width, (int)height, (unsigned long long)needed, (unsigned long)limit);
        return -1;
    }
    if (stride == tight) {
        return 0;
    }
    if (row_px < (uint64_t)width) {
        platform_log("glbridge: FAIL %s row length %d < width %d; dropped", what, (int)g_row_length, (int)width);
        return -1;
    }
    *scratch = (unsigned char *)bigbuf_get((size_t)(tight * (uint64_t)height));
    if (*scratch == NULL) {
        platform_log("glbridge: FAIL out of memory repacking a %dx%d %s; dropped", (int)width, (int)height, what);
        return -1;
    }
    for (y = 0; y < height; y++) {
        memcpy(*scratch + (size_t)(tight * (uint64_t)y), src + (size_t)(stride * (uint64_t)y), (size_t)tight);
    }
    *out = *scratch;
    if (!g_logged_repack) {
        g_logged_repack = 1;
        platform_log("glbridge: repacking %s rows (row length %d px, alignment %d) for VitaGL; first %dx%d", what,
                     (int)row_px, (int)g_alignment, (int)width, (int)height);
    }
    return 0;
}

void unpack_emul_glTexImage2D(GLenum target, GLint level, GLint internalformat, GLsizei width, GLsizei height,
                              GLint border, GLenum format, GLenum type, const void *pixels)
{
    const void *src;
    unsigned char *scratch;

    if (resolve_upload("glTexImage2D", width, height, format, type, pixels, &src, &scratch) != 0) {
        return;
    }
    glTexImage2D(target, level, internalformat, width, height, border, format, type, src);
    bigbuf_put(scratch);
    if (src != NULL) {
        unpack_emul_uploads++;
    }
}

void unpack_emul_glTexSubImage2D(GLenum target, GLint level, GLint xoffset, GLint yoffset, GLsizei width,
                                 GLsizei height, GLenum format, GLenum type, const void *pixels)
{
    const void *src;
    unsigned char *scratch;

    if (resolve_upload("glTexSubImage2D", width, height, format, type, pixels, &src, &scratch) != 0) {
        return;
    }
    glTexSubImage2D(target, level, xoffset, yoffset, width, height, format, type, src);
    bigbuf_put(scratch);
}

void *unpack_emul_override(const char *proc)
{
    static const struct {
        const char *name;
        void *fn;
    } table[] = {
        {"glBindBuffer", (void *)unpack_emul_glBindBuffer},
        {"glBindBufferARB", (void *)unpack_emul_glBindBuffer},
        {"glBufferData", (void *)unpack_emul_glBufferData},
        {"glBufferDataARB", (void *)unpack_emul_glBufferData},
        {"glBufferSubData", (void *)unpack_emul_glBufferSubData},
        {"glBufferSubDataARB", (void *)unpack_emul_glBufferSubData},
        {"glUnmapBuffer", (void *)unpack_emul_glUnmapBuffer},
        {"glUnmapBufferARB", (void *)unpack_emul_glUnmapBuffer},
        {"glUnmapBufferOES", (void *)unpack_emul_glUnmapBuffer},
        {"glDeleteBuffers", (void *)unpack_emul_glDeleteBuffers},
        {"glDeleteBuffersARB", (void *)unpack_emul_glDeleteBuffers},
        {"glPixelStorei", (void *)unpack_emul_glPixelStorei},
        {"glGetIntegerv", (void *)unpack_emul_glGetIntegerv},
        {"glTexImage2D", (void *)unpack_emul_glTexImage2D},
        {"glTexSubImage2D", (void *)unpack_emul_glTexSubImage2D},
        {"glTexSubImage2DEXT", (void *)unpack_emul_glTexSubImage2D},
    };
    size_t i;

    for (i = 0; proc != NULL && i < sizeof(table) / sizeof(table[0]); i++) {
        if (strcmp(proc, table[i].name) == 0) {
            return table[i].fn;
        }
    }
    return NULL;
}
