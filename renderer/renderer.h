#ifndef RENPYVITA_RENDERER_H
#define RENPYVITA_RENDERER_H

#include <stdint.h>
#include <stddef.h>

/*
 * Renderer-independent 2D interface.
 *
 * The VitaGL backend is the only implementation in this milestone. The
 * interface intentionally exposes no GL types so that a future SceGxm backend
 * can be evaluated without changing the application or runtime layer.
 *
 * Colours are 0xRRGGBBAA.
 */

typedef struct RendererTexture RendererTexture;

typedef enum RendererBlendMode {
    RENDERER_BLEND_NONE = 0,
    RENDERER_BLEND_STRAIGHT_ALPHA = 1,
    RENDERER_BLEND_PREMULTIPLIED = 2
} RendererBlendMode;

typedef struct RendererSprite {
    /* Screen-space position of the anchor point. */
    float x;
    float y;

    /* Draw size. If zero, the texture's native size is used. */
    float width;
    float height;

    /* Anchor in 0..1 texture space; (0,0) is top-left. */
    float anchor_x;
    float anchor_y;

    float rotation_degrees;
    float opacity; /* 0..1 */

    /* UV crop in top-left-origin texture space. */
    float u0;
    float v0;
    float u1;
    float v1;

    RendererBlendMode blend;
} RendererSprite;

typedef struct RendererStats {
    uint32_t frame_index;
    uint32_t draw_calls;
    uint32_t sprites;
    uint32_t texture_binds;
    uint32_t texture_count;
    size_t texture_bytes;
    double submit_ms;

    /* vitaGL pool counters; zero when unavailable. */
    size_t gl_vram_free;
    size_t gl_vram_total;
    size_t gl_ram_free;
    size_t gl_ram_total;
    size_t gl_phycont_free;
    size_t gl_phycont_total;
} RendererStats;

/* Before renderer_init: whether VitaGL's spinning boot logo shows (default
 * 1). Off for launches from inside the app (TEST_REPORT 7cu). */
void renderer_set_boot_logo(int show);
int renderer_init(int width, int height);
void renderer_shutdown(void);
/* After renderer_shutdown, while VitaGL is still up and nothing else draws
 * (renpy7.bin, before Ren'Py opens its display): drawing again. Returns 0,
 * or -1 when VitaGL never started. */
int renderer_resume(void);
int renderer_is_ready(void);

/* 1 once VitaGL has been initialised in this process (it is never torn
 * down), with the framebuffer size. Used by the SDL GL bridge. */
int renderer_vitagl_alive(int *width, int *height);

RendererTexture *renderer_texture_create(const void *rgba, int width, int height);
void renderer_texture_destroy(RendererTexture *texture);
int renderer_texture_width(const RendererTexture *texture);
int renderer_texture_height(const RendererTexture *texture);
size_t renderer_texture_bytes(const RendererTexture *texture);

void renderer_begin_frame(uint32_t clear_rgba);
void renderer_draw_sprite(const RendererTexture *texture, const RendererSprite *sprite);
void renderer_draw_rect(float x, float y, float width, float height, uint32_t rgba);
void renderer_draw_text(float x, float y, float scale, const char *text, uint32_t rgba);
void renderer_end_frame(void);

RendererStats renderer_get_stats(void);

/* Per-texture creation log lines (on by default); the picker turns them off
 * while it builds its many small UI textures. */
void renderer_set_texture_logging(int on);

/* VitaGL pool free bytes (VRAM = CDRAM textures, RAM = its user-RAM pool);
 * valid while VitaGL is alive, also after renderer_shutdown. 0 if not. */
void renderer_vitagl_pool_free(size_t *vram_free, size_t *ram_free);
void renderer_log_capabilities(void);

#define RENPYVITA_RGBA(r, g, b, a) \
    ((((uint32_t)(r) & 0xFFu) << 24) | (((uint32_t)(g) & 0xFFu) << 16) | \
     (((uint32_t)(b) & 0xFFu) << 8) | ((uint32_t)(a) & 0xFFu))

#endif
