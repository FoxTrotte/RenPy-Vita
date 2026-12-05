#include "renderer/renderer.h"
#include "platform/platform.h"

#include <math.h>
#include <stdlib.h>
#include <string.h>

#include <vitaGL.h>
#include <psp2/kernel/sysmem.h>

// stb_easy_font is vendored third-party code. Keep its warnings local so the
// project's own -Wall -Wextra output stays meaningful.
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wmissing-braces"
#pragma GCC diagnostic ignored "-Wunused-function"
#include "stb_easy_font.h"
#pragma GCC diagnostic pop

#define MAX_BATCH_QUADS 512

typedef struct BatchVertex {
    float x;
    float y;
    float u;
    float v;
    uint32_t color;
} BatchVertex;

struct RendererTexture {
    GLuint id;
    int width;
    int height;
    size_t bytes;
};

typedef struct BatchState {
    BatchVertex vertices[MAX_BATCH_QUADS * 4];
    int quads;
    const RendererTexture *texture;
    RendererBlendMode blend;
} BatchState;

static int g_ready = 0;
static size_t g_pool_ram, g_pool_vram; /* D-044 pool sizes chosen at init */
/* VitaGL's lifetime is the process: set once vglInit succeeded, never
 * cleared (renderer_shutdown does not call vglEnd). The SDL GL bridge
 * (sdl_gl_bridge.c) hands this GL context to Ren'Py. */
static int g_vgl_alive = 0;
static int g_width = 960;
static int g_height = 544;
static RendererStats g_stats;
static BatchState g_batch;
static uint32_t g_frame_index = 0;
static double g_submit_start = 0.0;

static uint8_t color_r(uint32_t c) { return (uint8_t)((c >> 24) & 0xFF); }
static uint8_t color_g(uint32_t c) { return (uint8_t)((c >> 16) & 0xFF); }
static uint8_t color_b(uint32_t c) { return (uint8_t)((c >> 8) & 0xFF); }
static uint8_t color_a(uint32_t c) { return (uint8_t)(c & 0xFF); }

static void apply_blend(RendererBlendMode blend) {
    switch (blend) {
        case RENDERER_BLEND_NONE:
            glDisable(GL_BLEND);
            break;
        case RENDERER_BLEND_STRAIGHT_ALPHA:
            glEnable(GL_BLEND);
            glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA);
            break;
        case RENDERER_BLEND_PREMULTIPLIED:
            glEnable(GL_BLEND);
            glBlendFunc(GL_ONE, GL_ONE_MINUS_SRC_ALPHA);
            break;
        default:
            glDisable(GL_BLEND);
            break;
    }
}

static void batch_flush(void) {
    if (g_batch.quads == 0) {
        return;
    }

    glBindTexture(GL_TEXTURE_2D, g_batch.texture ? g_batch.texture->id : 0);
    g_stats.texture_binds++;
    apply_blend(g_batch.blend);

    if (g_batch.texture) {
        glEnable(GL_TEXTURE_2D);
    } else {
        glDisable(GL_TEXTURE_2D);
    }

    glBegin(GL_QUADS);
    for (int i = 0; i < g_batch.quads * 4; ++i) {
        const BatchVertex *v = &g_batch.vertices[i];
        glColor4ub(color_r(v->color), color_g(v->color), color_b(v->color), color_a(v->color));
        if (g_batch.texture) {
            glTexCoord2f(v->u, v->v);
        }
        glVertex2f(v->x, v->y);
    }
    glEnd();

    g_stats.draw_calls++;
    g_batch.quads = 0;
}

static void batch_prepare(const RendererTexture *texture, RendererBlendMode blend) {
    if (g_batch.quads > 0 && (g_batch.texture != texture || g_batch.blend != blend)) {
        batch_flush();
    }
    g_batch.texture = texture;
    g_batch.blend = blend;
}

static void batch_add_quad(const RendererTexture *texture,
                           RendererBlendMode blend,
                           const float xy[4][2],
                           const float uv[4][2],
                           uint32_t color) {
    batch_prepare(texture, blend);
    if (g_batch.quads >= MAX_BATCH_QUADS) {
        batch_flush();
        g_batch.texture = texture;
        g_batch.blend = blend;
    }

    BatchVertex *out = &g_batch.vertices[g_batch.quads * 4];
    for (int i = 0; i < 4; ++i) {
        out[i].x = xy[i][0];
        out[i].y = xy[i][1];
        out[i].u = uv[i][0];
        out[i].v = uv[i][1];
        out[i].color = color;
    }
    g_batch.quads++;
    g_stats.sprites++;
}

/* Pinned VitaGL (e119b3ec) supports only GL_UNPACK_ROW_LENGTH in
 * glPixelStorei; anything else raises GL_INVALID_ENUM (source/textures.c
 * line 1711). GL_UNPACK_ALIGNMENT (called from renderer_init in the past)
 * hit exactly that. Its fast_store path reads rows as tightly packed
 * anyway, which matches the stride our RGBA uploads use, so no replacement
 * call is needed.
 *
 * glGetError pops the OLDEST queued error, so an error raised by one call
 * otherwise surfaces later at an unrelated call's check and makes a healthy
 * upload look broken. gl_clear_gl_errors() drains the queue instead; every
 * place that checks a return status drains first. See TEST_REPORT 7n. */static const char *gl_error_name(GLenum err) {
    switch (err) {
    case GL_NO_ERROR: return "NONE";
    case GL_INVALID_ENUM: return "INVALID_ENUM";
    case GL_INVALID_VALUE: return "INVALID_VALUE";
    case GL_INVALID_OPERATION: return "INVALID_OPERATION";
    case GL_OUT_OF_MEMORY: return "OUT_OF_MEMORY";
    case GL_STACK_OVERFLOW: return "STACK_OVERFLOW";
    case GL_STACK_UNDERFLOW: return "STACK_UNDERFLOW";
    default: return "UNKNOWN";
    }
}

static GLenum gl_clear_gl_errors(void) {
    GLenum first = GL_NO_ERROR;
    for (int i = 0; i < 64; ++i) {
        GLenum err = glGetError();
        if (err == GL_NO_ERROR) {
            return first;
        }
        if (first == GL_NO_ERROR) {
            first = err;
        }
    }
    return first;
}

static void gl_log_pending_errors(const char *where) {
    GLenum err = gl_clear_gl_errors();
    if (err != GL_NO_ERROR) {
        platform_log("renderer: %s: pending GL errors, first=%s (0x%04X)",
                     where, gl_error_name(err), (unsigned)err);
    }
}

/* Largest block of `type` at most `want` bytes (1 MiB steps, down to `min`)
 * that the kernel grants right now; released again. 0 if even `min` fails.
 * VitaGL does not check its pool allocations (mem_utils.c vgl_mem_init): a
 * refused pool is left without an mspace and the first vglMemFree() crashes
 * (TEST_REPORT 7bh: a 72 MiB USER_RW_UNCACHE request failed on device). */
static size_t renderer_fit_block(SceKernelMemBlockType type, size_t want, size_t min) {
    const size_t MIB = 1024u * 1024u;
    size_t size;

    for (size = want & ~(MIB - 1); size >= min && size > 0; size -= MIB) {
        SceUID uid = sceKernelAllocMemBlock("renpyvita_probe", type, size, NULL);
        if (uid >= 0) {
            sceKernelFreeMemBlock(uid);
            return size;
        }
    }
    return 0;
}

/* VitaGL's boot logo (TEST_REPORT 7cu). vglInit starts a spinning logo on a
 * thread of its own, which runs until the first frame is drawn. The owner
 * wants it once, when the app opens; not when renpy7.bin starts a game or
 * when the menu comes back after one. Off: a custom splash that draws
 * nothing on a black screen (vglSetupCustomSplashscreen, the pinned
 * splashscreen.c: with an init callback the default logo's shaders and
 * vertices are never set up, and with the main callback reporting finished
 * the thread ends as soon as the first frame asks it to), commit hash
 * transparent. */
static int g_boot_logo = 1;

void renderer_set_boot_logo(int show)
{
    g_boot_logo = show ? 1 : 0;
}

static GLboolean blank_splash(const vglSplashDetails *details)
{
    (void)details;
    return GL_TRUE;
}

int renderer_init(int width, int height) {
    g_width = width;
    g_height = height;

    /* Pinned VitaGL (e119b3ec) return-semantics quirk: vglInitWithCustomSizes
     * returns its internal `res_fallback` flag (source/vgl.c lines 246, 252,
     * 540), which is GL_TRUE only when the requested resolution had to be
     * clamped to the display's maximum. On a normal 960x544 console a fully
     * successful init therefore returns GL_FALSE. The header (source/vitaGL.h
     * line 1204) says only "Simple vitaGL init function" and documents
     * nothing about the return; upstream samples never check it.
     *
     * Hardware evidence for this: in the 2026-11-17 device run (TEST_REPORT
     * 2L/7l) the VitaGL splash screen was visible, and invoke_splashscreen()
     * runs only after GXM init, memory pools, the GXM context, the display
     * render target and the shader patcher have all succeeded. The failure we
     * logged was our own success test, not the driver.
     *
     * The only genuine failure path in the pinned source is the double-init
     * early-out (vgl_inited, vgl.c:206-208), which cannot occur here: this is
     * the one and only vglInit call in the process. So log the value and
     * verify the pipeline with a real frame instead of trusting this flag. */
    /* Pool sizing, pinned VitaGL (e119b3ec): vglInit(pool) expands to
     * vglInitExtended(pool, w, h, ram_threshold=0x1000000, MSAA_4X)
     * (source/vgl.c:520-522), which sizes every pool as "all free memory
     * minus that threshold" (vglInitWithCustomThreshold, vgl.c:496-509) —
     * the RAM pool eats all free user RAM down to 16 MiB, the CDRAM pool ALL
     * free CDRAM, and the CDLG pool SCE_KERNEL_MAX_MAIN_CDIALOG_MEM_SIZE
     * (which is what consumed the PHYCONT region in the 2026-11-18 run:
     * phycont_free 0x01A00000 at launch, 0 after init, §7p). That starves
     * everything else in the process: CPython cannot share user RAM with it.
     *
     * vglInitWithCustomSizes takes explicit pool sizes instead. Measured
     * needs from the 7p run: GL pools for 3.5 MiB of test textures, vertex
     * batches, the display target and shader patcher. Chosen:
     *   user RAM pool   12 MiB (vertex/index/upload buffers)
     *   CDRAM pool      96 MiB (textures + 4X-MSAA display target; CDRAM is
     *                          useless to Python, so give VitaGL nearly all
     *                          of it and keep an 8 MiB kernel margin)
     *   PHYCONT pool     2 MiB (GXM patcher/host allocs)
     *   CDLG pool        none (since 7bw: it disabled the system keyboard)
     * leaving ~108 MiB of user RAM for the application (CPython 3.12 baseline
     * measured ~8 MiB in the 7l probe). Re-measure on device (7r). */
    /* Pool sizes from what is free now (D-044, TEST_REPORT 7bf): Ren'Py games
     * fill every texture pool VitaGL has, and when an allocation fails VitaGL
     * sleeps 1 s per garbage-collection retry - multi-second freezes on
     * device. The newlib heap leaves a reserve of user RAM (platform/vita/
     * heap.c); VitaGL's RAM pool (textures spill there when CDRAM is full)
     * takes it minus room for thread stacks, system modules and, since
     * D-047, the large allocations heap.c serves outside the heap. CDRAM: all
     * but a small margin. No MSAA: Ren'Py draws textured 2D quads, and 4x MSAA
     * quadrupled the display's and every FBO's depth/colour buffers. */
    PlatformMemoryInfo mem;
    size_t ram_pool = 12u * 1024 * 1024, vram_pool = 96u * 1024 * 1024;
    const size_t MIB = 1024u * 1024u;

    platform_get_memory_info(&mem);
    if (mem.available) {
        size_t user = mem.user_free, cdram = mem.cdram_free;
        /* Big-heap mode (platform/vita/heap.c, TEST_REPORT 7cy, 7cz): the
         * heap left less; VitaGL's pool asks for 48 MiB, its ~36 MiB plus
         * a little room for textures that do not fit in CDRAM. */
        extern int renpyvita_big_heap;

        if (renpyvita_big_heap == 2) {
            /* eboot.bin's big-heap mode (heap.c, TEST_REPORT 7dl): the pool
             * the normal mode gives, from a 40 MiB smaller reserve. */
            ram_pool = user > 60 * MIB ? (user - 48 * MIB) & ~(MIB - 1) : 12 * MIB;
        } else if (renpyvita_big_heap) {
            /* The pool device run H had (48 asked, 44 kept): VitaGL takes
             * ~36.5 MiB of it before Ren'Py starts (TEST_REPORT 7cz). */
            ram_pool = user > 56 * MIB ? 48 * MIB : (user > 16 * MIB ? (user - 8 * MIB) & ~(MIB - 1) : 12 * MIB);
        } else if (user > 100 * MIB) {
            ram_pool = (user - 88 * MIB) & ~(MIB - 1);
        }
        if (ram_pool > 128 * MIB) {
            ram_pool = 128 * MIB;
        }
        /* sceGxmInitialize (VitaGL init_gxm, which runs before the pools are
         * created) takes the 16 MiB parameter buffer from CDRAM: the pool must
         * fit in what is left (TEST_REPORT 7bi: 100-104 MiB pools were
         * refused with 112 MiB free; 96 = 112 - 16 always worked). */
        if (cdram > 16 * MIB + 32 * MIB) {
            vram_pool = (cdram - 16 * MIB) & ~(MIB - 1);
        }
    }
    {
        /* VitaGL allocates the CDRAM pool as USER_CDRAM_RW and the RAM pool as
         * USER_RW_UNCACHE (has_cached_mem is off by default). */
        size_t want_ram = ram_pool, want_vram = vram_pool;
        /* Probe pool + parameter buffer together, as both will be live. */
        size_t got_vram = renderer_fit_block(SCE_KERNEL_MEMBLOCK_TYPE_USER_CDRAM_RW, vram_pool + 16 * MIB, 48 * MIB);

        got_vram = got_vram > 16 * MIB ? got_vram - 16 * MIB : 0;
        size_t got_ram = renderer_fit_block(SCE_KERNEL_MEMBLOCK_TYPE_USER_RW_UNCACHE, ram_pool, 8 * MIB);

        /* RAM: leave a margin below the largest block granted. CDRAM: the
         * parameter buffer is already accounted for. */
        vram_pool = got_vram;
        ram_pool = got_ram > 12 * MIB ? got_ram - 4 * MIB : got_ram;
        platform_log("renderer: pool probe: CDRAM pool wanted %u MiB (+16 MiB sceGxm parameter buffer), granted %u -> "
                     "pool %u MiB; RAM (uncached) "
                     "wanted %u MiB, largest granted %u -> pool %u MiB",
                     (unsigned)(want_vram >> 20), (unsigned)(got_vram >> 20), (unsigned)(vram_pool >> 20),
                     (unsigned)(want_ram >> 20), (unsigned)(got_ram >> 20), (unsigned)(ram_pool >> 20));
        if (vram_pool == 0 || ram_pool == 0) {
            platform_log("renderer: FAIL a VitaGL pool cannot be allocated at all");
            return -1;
        }
    }
    g_pool_ram = ram_pool;
    g_pool_vram = vram_pool;
    if (!g_boot_logo) {
        vglSetupCustomSplashscreen(blank_splash, blank_splash, blank_splash, GL_TRUE);
        vglSetCustomSplashscreenHashColor(0.0f, 0.0f, 0.0f, 0.0f);
    }
    platform_log("renderer: VitaGL boot logo %s", g_boot_logo ? "shown" : "off (blank splash)");
    GLboolean vgl_result = vglInitWithCustomSizes(
        0x100000 /* legacy pool: 1 MiB, unchanged from the 7p baseline */,
        width, height,
        ram_pool,                /* VGL_MEM_RAM    */
        vram_pool,               /* VGL_MEM_VRAM   */
        2 * 1024 * 1024,         /* VGL_MEM_PHYCONT */
        /* CDLG: none. Pinned VitaGL (utils/mem_utils.c vgl_mem_init) turns a
         * non-zero size into a texture pool carved from the memory the
         * system keeps for common dialogs, and then disables its own dialog
         * support (vgl_has_cdlg_support = GL_FALSE, so vglSwapBuffers(GL_TRUE)
         * never calls sceCommonDialogUpdate). With 1 MiB taken, the Vita's
         * keyboard failed: sceImeDialogInit 0x800204c4 on device (TEST_REPORT
         * 7bw; Vita3K draws dialogs itself and did not show it). */
        0,
        SCE_GXM_MULTISAMPLE_NONE);
    platform_log("renderer: vglInitWithCustomSizes returned %d (0 = normal full-resolution init, 1 = resolution was clamped)",
                 (int)vgl_result);

    g_ready = 1;
    g_vgl_alive = 1;
    g_frame_index = 0;
    memset(&g_stats, 0, sizeof(g_stats));
    memset(&g_batch, 0, sizeof(g_batch));

    glClearColor(0.0f, 0.0f, 0.0f, 1.0f);
    glDisable(GL_DEPTH_TEST);
    glDisable(GL_CULL_FACE);
    glDisable(GL_SCISSOR_TEST);

    glMatrixMode(GL_PROJECTION);
    glLoadIdentity();
    /* Top-left origin, matching Ren'Py's screen coordinate convention. */
    glOrtho(0.0, (double)g_width, (double)g_height, 0.0, -1.0, 1.0);
    glMatrixMode(GL_MODELVIEW);
    glLoadIdentity();

    platform_log("renderer: VitaGL initialised, %dx%d, legacy 1 MiB + ram %u MiB + vram %u MiB + phycont 2 MiB "
                 "pools (none in the system-dialog memory), no MSAA (D-044)",
                 g_width, g_height, (unsigned)(g_pool_ram >> 20), (unsigned)(g_pool_vram >> 20));
    renderer_log_capabilities();

    /* One real frame before anything depends on the pipeline: if the GXM
     * context, render target or shader patcher were actually broken, this is
     * where it would show, not in a return flag. */
    glClear(GL_COLOR_BUFFER_BIT);
    vglSwapBuffers(GL_FALSE);
    platform_log("renderer: proof frame drawn (clear + swap)");

    /* Anything queued above drifts forward and would be blamed on the first
     * later call whose error we check. Surface it where it actually
     * happened. */
    gl_log_pending_errors("init");
    return 0;
}

void renderer_shutdown(void) {
    if (!g_ready) {
        return;
    }
    batch_flush();
    g_ready = 0;
    platform_log("renderer: shutdown (textures still owned by caller must be destroyed first)");
}

int renderer_resume(void) {
    /* renderer_shutdown releases nothing but the ready flag (the shaders
     * and VitaGL stay), so drawing can resume as long as VitaGL is up. */
    if (!g_vgl_alive) {
        return -1;
    }
    g_ready = 1;
    return 0;
}

int renderer_is_ready(void) {
    return g_ready;
}

int renderer_vitagl_alive(int *width, int *height) {
    if (width) {
        *width = g_width;
    }
    if (height) {
        *height = g_height;
    }
    return g_vgl_alive;
}

static int g_log_textures = 1;

void renderer_vitagl_pool_free(size_t *vram_free, size_t *ram_free) {
    *vram_free = g_vgl_alive ? vglMemFree(VGL_MEM_VRAM) : 0;
    *ram_free = g_vgl_alive ? vglMemFree(VGL_MEM_RAM) : 0;
}

void renderer_set_texture_logging(int on) {
    g_log_textures = on;
}

RendererTexture *renderer_texture_create(const void *rgba, int width, int height) {
    if (!g_ready || !rgba || width <= 0 || height <= 0) {
        return NULL;
    }

    GLint max_texture = 0;
    glGetIntegerv(GL_MAX_TEXTURE_SIZE, &max_texture);
    if (max_texture > 0 && (width > max_texture || height > max_texture)) {
        platform_log("renderer: texture %dx%d exceeds GL_MAX_TEXTURE_SIZE %d", width, height, max_texture);
        return NULL;
    }

    RendererTexture *texture = calloc(1, sizeof(*texture));
    if (!texture) {
        return NULL;
    }

    glGenTextures(1, &texture->id);
    glBindTexture(GL_TEXTURE_2D, texture->id);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);

    /* Drain anything queued by earlier calls so the check below belongs to
     * this upload alone. */
    gl_log_pending_errors("pre-upload");

    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, width, height, 0, GL_RGBA, GL_UNSIGNED_BYTE, rgba);

    GLenum err = glGetError();
    if (err != GL_NO_ERROR) {
        platform_log("renderer: glTexImage2D(%dx%d) failed: %s (0x%04X)",
                     width, height, gl_error_name(err), (unsigned)err);
        glDeleteTextures(1, &texture->id);
        free(texture);
        return NULL;
    }

    texture->width = width;
    texture->height = height;
    texture->bytes = (size_t)width * (size_t)height * 4u;
    g_stats.texture_count++;
    g_stats.texture_bytes += texture->bytes;
    if (g_log_textures) {
        platform_log("renderer: texture id=%u %dx%d (%u bytes)", texture->id, width, height,
                     (unsigned)texture->bytes);
    }
    return texture;
}

void renderer_texture_destroy(RendererTexture *texture) {
    if (!texture) {
        return;
    }
    if (g_ready) {
        batch_flush();
        glDeleteTextures(1, &texture->id);
    }
    if (g_stats.texture_count > 0) {
        g_stats.texture_count--;
    }
    if (g_stats.texture_bytes >= texture->bytes) {
        g_stats.texture_bytes -= texture->bytes;
    }
    free(texture);
}

int renderer_texture_width(const RendererTexture *texture) {
    return texture ? texture->width : 0;
}

int renderer_texture_height(const RendererTexture *texture) {
    return texture ? texture->height : 0;
}

size_t renderer_texture_bytes(const RendererTexture *texture) {
    return texture ? texture->bytes : 0;
}

void renderer_begin_frame(uint32_t clear_rgba) {
    g_submit_start = platform_time_seconds();
    g_stats.draw_calls = 0;
    g_stats.sprites = 0;
    g_stats.texture_binds = 0;
    g_stats.submit_ms = 0.0;

    glClearColor((float)color_r(clear_rgba) / 255.0f,
                 (float)color_g(clear_rgba) / 255.0f,
                 (float)color_b(clear_rgba) / 255.0f,
                 (float)color_a(clear_rgba) / 255.0f);
    glClear(GL_COLOR_BUFFER_BIT);
}

void renderer_draw_sprite(const RendererTexture *texture, const RendererSprite *sprite) {
    if (!g_ready || !texture || !sprite || sprite->opacity <= 0.001f) {
        return;
    }

    float width = sprite->width > 0.0f ? sprite->width : (float)texture->width;
    float height = sprite->height > 0.0f ? sprite->height : (float)texture->height;
    if (width <= 0.0f || height <= 0.0f) {
        return;
    }

    float ax = sprite->anchor_x * width;
    float ay = sprite->anchor_y * height;
    float local[4][2] = {
        {-ax, -ay},
        {width - ax, -ay},
        {width - ax, height - ay},
        {-ax, height - ay},
    };

    float rad = sprite->rotation_degrees * 3.14159265358979323846f / 180.0f;
    float c = cosf(rad);
    float s = sinf(rad);

    float xy[4][2];
    for (int i = 0; i < 4; ++i) {
        float lx = local[i][0];
        float ly = local[i][1];
        xy[i][0] = sprite->x + lx * c - ly * s;
        xy[i][1] = sprite->y + lx * s + ly * c;
    }

    /* stb_image returns top-down rows, so the top edge uses v0. */
    float uv[4][2] = {
        {sprite->u0, sprite->v0},
        {sprite->u1, sprite->v0},
        {sprite->u1, sprite->v1},
        {sprite->u0, sprite->v1},
    };

    uint8_t alpha = (uint8_t)(sprite->opacity * 255.0f + 0.5f);
    uint32_t color = RENPYVITA_RGBA(255, 255, 255, alpha);
    batch_add_quad(texture, sprite->blend, xy, uv, color);
}

void renderer_draw_rect(float x, float y, float width, float height, uint32_t rgba) {
    if (!g_ready || width <= 0.0f || height <= 0.0f) {
        return;
    }

    float xy[4][2] = {
        {x, y},
        {x + width, y},
        {x + width, y + height},
        {x, y + height},
    };
    float uv[4][2] = {{0, 0}, {0, 0}, {0, 0}, {0, 0}};
    batch_add_quad(NULL, RENDERER_BLEND_STRAIGHT_ALPHA, xy, uv, rgba);
}

void renderer_draw_text(float x, float y, float scale, const char *text, uint32_t rgba) {
    if (!g_ready || !text || scale <= 0.0f) {
        return;
    }

    static char vertex_buffer[16384];
    int quads = stb_easy_font_print(0.0f, 0.0f, (char *)text, NULL, vertex_buffer, sizeof(vertex_buffer));
    if (quads <= 0) {
        return;
    }

    batch_flush();
    glDisable(GL_TEXTURE_2D);
    apply_blend(RENDERER_BLEND_STRAIGHT_ALPHA);
    glColor4ub(color_r(rgba), color_g(rgba), color_b(rgba), color_a(rgba));

    const float *v = (const float *)vertex_buffer;
    glBegin(GL_QUADS);
    for (int q = 0; q < quads; ++q) {
        for (int i = 0; i < 4; ++i) {
            const float *p = v + (q * 4 + i) * 4;
            glVertex2f(x + p[0] * scale, y + p[1] * scale);
        }
    }
    glEnd();
    g_stats.draw_calls++;
}

void renderer_end_frame(void) {
    if (!g_ready) {
        return;
    }
    batch_flush();
    g_stats.submit_ms = (platform_time_seconds() - g_submit_start) * 1000.0;

    /* Pool statistics walk every block of each pool: refresh once a second,
     * not every frame (D-044 pools are large). */
    if (g_frame_index % 60 == 0) {
        g_stats.gl_vram_free = vglMemFree(VGL_MEM_VRAM);
        g_stats.gl_vram_total = vglMemTotal(VGL_MEM_VRAM);
        g_stats.gl_ram_free = vglMemFree(VGL_MEM_RAM);
        g_stats.gl_ram_total = vglMemTotal(VGL_MEM_RAM);
        g_stats.gl_phycont_free = vglMemFree(VGL_MEM_PHYCONT);
        g_stats.gl_phycont_total = vglMemTotal(VGL_MEM_PHYCONT);
    }

    g_stats.frame_index = ++g_frame_index;
    vglSwapBuffers(GL_FALSE);
}

RendererStats renderer_get_stats(void) {
    return g_stats;
}

void renderer_log_capabilities(void) {
    const GLubyte *vendor = glGetString(GL_VENDOR);
    const GLubyte *renderer = glGetString(GL_RENDERER);
    const GLubyte *version = glGetString(GL_VERSION);
    const GLubyte *extensions = glGetString(GL_EXTENSIONS);
    GLint max_texture = 0;
    GLint max_renderbuffer = 0;
    GLint max_viewport[2] = {0, 0};

    glGetIntegerv(GL_MAX_TEXTURE_SIZE, &max_texture);
    glGetIntegerv(GL_MAX_RENDERBUFFER_SIZE, &max_renderbuffer);
    glGetIntegerv(GL_MAX_VIEWPORT_DIMS, max_viewport);

    platform_log("GL_VENDOR: %s", vendor ? (const char *)vendor : "(null)");
    platform_log("GL_RENDERER: %s", renderer ? (const char *)renderer : "(null)");
    platform_log("GL_VERSION: %s", version ? (const char *)version : "(null)");
    platform_log("GL_MAX_TEXTURE_SIZE: %d", max_texture);
    platform_log("GL_MAX_RENDERBUFFER_SIZE: %d", max_renderbuffer);
    platform_log("GL_MAX_VIEWPORT_DIMS: %d x %d", max_viewport[0], max_viewport[1]);
    if (extensions) {
        platform_log("GL_EXTENSIONS: %.900s%s", (const char *)extensions,
                     strlen((const char *)extensions) > 900 ? "..." : "");
    } else {
        platform_log("GL_EXTENSIONS: (null)");
    }
}
