/*
 * picker_view's drawing on the app's VitaGL renderer; see picker_backend.h.
 */
#include "app/picker_backend.h"

#include <string.h>

#include "renderer/renderer.h"


static void *be_upload(void *ctx, const UiCanvas *c)
{
    (void)ctx;
    return renderer_texture_create(c->px, c->w, c->h);
}

static void be_release(void *ctx, void *tex)
{
    (void)ctx;
    renderer_texture_destroy((RendererTexture *)tex);
}

static void be_draw(void *ctx, void *tex, int x, int y, int w, int h)
{
    RendererSprite s;

    (void)ctx;
    memset(&s, 0, sizeof(s));
    s.x = (float)x;
    s.y = (float)y;
    s.width = (float)w;
    s.height = (float)h;
    s.opacity = 1.0f;
    s.u1 = 1.0f;
    s.v1 = 1.0f;
    s.blend = RENDERER_BLEND_STRAIGHT_ALPHA;
    renderer_draw_sprite((const RendererTexture *)tex, &s);
}

static void be_fill(void *ctx, int x, int y, int w, int h, uint32_t rgba)
{
    (void)ctx;
    renderer_draw_rect((float)x, (float)y, (float)w, (float)h, rgba);
}

UiBackend picker_backend(void)
{
    UiBackend be = {NULL, be_upload, be_release, be_draw, be_fill};

    return be;
}
