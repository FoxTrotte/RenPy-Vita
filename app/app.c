#include <malloc.h>
#include "app/memory_budget.h"
#include "app/movie_prep.h"
#include "app/app.h"

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "assets/asset_loader.h"
#include "app/diagnostics.h"
#include "app/picker.h"

#include <SDL2/SDL.h>
#include <psp2/appmgr.h>
#include <psp2/io/fcntl.h>
#include "platform/vita/handoff.h"
#include "app/playtime.h"
#include "app/webp_check.h"

#include <psp2/power.h>
#include "platform/platform.h"
#include "renderer/renderer.h"
#include "runtime/renpy/rpyc/rpyc_reader.h"
#include "runtime/python/pyhost.h"

#define SCREEN_WIDTH 960
#define SCREEN_HEIGHT 544
#define FRAME_HISTORY 180

static const int k_scene_layers[] = {1, 10, 30, 60, 100};
static const int k_scene_count = (int)(sizeof(k_scene_layers) / sizeof(k_scene_layers[0]));

/*
 * Automatic self-test.
 *
 * One launch has to answer every question we would otherwise install a
 * separate VPK for: does the program start, does VitaGL come up, do textures
 * upload, does blending work, how does the renderer scale from 1 to 100
 * layers, and does the overlay draw. The phases below walk all of that in
 * about 22 seconds and then exit, writing a summary to log.txt.
 *
 * This is a benchmark, not a game loop: each phase resets the frame window so
 * the median/p95 numbers belong to that phase alone.
 */
typedef struct SelfTestPhase {
    const char *name;
    int scene;        /* index into k_scene_layers */
    int opaque;       /* use the opaque sprite */
    int large;        /* use the large texture */
    int animate_all;  /* animate every layer, not every fifth */
    double seconds;
} SelfTestPhase;

static const SelfTestPhase k_selftest_phases[] = {
    {"1 layer",                 0, 0, 0, 0, 3.0},
    {"10 layers",               1, 0, 0, 0, 3.0},
    {"30 layers",               2, 0, 0, 0, 3.0},
    {"60 layers",               3, 0, 0, 0, 3.0},
    {"100 layers",              4, 0, 0, 0, 3.0},
    {"100 layers, opaque",      4, 1, 0, 0, 2.0},
    {"100 layers, large tex",   4, 0, 1, 0, 2.0},
    {"100 layers, all animated", 4, 0, 0, 1, 3.0},
};

#define SELFTEST_PHASE_COUNT \
    ((int)(sizeof(k_selftest_phases) / sizeof(k_selftest_phases[0])))
#define SELFTEST_MAX_PHASES 16

typedef struct AppState {
    RendererTexture *background;
    RendererTexture *sprite;
    RendererTexture *sprite_opaque;
    RendererTexture *photo;

    float sprite_x;
    float sprite_y;
    float user_scale;
    float user_opacity;

    int scene_index;
    int debug_visible;
    int animate_all;
    int use_opaque_sprite;
    int use_large_texture;

    int prev_start;
    int prev_select;
    int prev_l3;
    int prev_triangle;
    int prev_cross;
    int prev_r3;
    int prev_r1;
    int prev_l1;

    double start_time;
    double last_frame_time;
    double window_start;
    int window_frames;

    double frame_ms[FRAME_HISTORY];
    int frame_ms_count;
    int frame_ms_next;

    double median_ms;
    double p95_ms;
    double fps;

    /* Automatic self-test (see k_selftest_phases). */
    int selftest;
    int phase;
    double phase_start;
    int phase_valid[SELFTEST_MAX_PHASES];
    double phase_median[SELFTEST_MAX_PHASES];
    double phase_p95[SELFTEST_MAX_PHASES];
    double phase_fps[SELFTEST_MAX_PHASES];
    unsigned phase_draws[SELFTEST_MAX_PHASES];
    unsigned phase_sprites[SELFTEST_MAX_PHASES];
} AppState;

static int rising_edge(int current, int *previous) {
    int edge = current && !*previous;
    *previous = current;
    return edge;
}

static int compare_double(const void *a, const void *b) {
    double da = *(const double *)a;
    double db = *(const double *)b;
    return (da > db) - (da < db);
}

static void push_frame_time(AppState *app, double ms) {
    app->frame_ms[app->frame_ms_next] = ms;
    app->frame_ms_next = (app->frame_ms_next + 1) % FRAME_HISTORY;
    if (app->frame_ms_count < FRAME_HISTORY) {
        app->frame_ms_count++;
    }
}

static void compute_frame_stats(AppState *app, double now) {
    if (app->frame_ms_count == 0) {
        return;
    }

    double sorted[FRAME_HISTORY];
    memcpy(sorted, app->frame_ms, sizeof(double) * (size_t)app->frame_ms_count);
    qsort(sorted, (size_t)app->frame_ms_count, sizeof(double), compare_double);

    app->median_ms = sorted[app->frame_ms_count / 2];
    int p95_index = (int)((double)app->frame_ms_count * 0.95);
    if (p95_index >= app->frame_ms_count) {
        p95_index = app->frame_ms_count - 1;
    }
    app->p95_ms = sorted[p95_index];

    double elapsed = now - app->window_start;
    if (elapsed > 0.001) {
        app->fps = (double)app->window_frames / elapsed;
    }
    app->window_start = now;
    app->window_frames = 0;
}

static float clampf(float value, float lo, float hi) {
    if (value < lo) return lo;
    if (value > hi) return hi;
    return value;
}

static void reset_frame_window(AppState *app, double now) {
    app->frame_ms_count = 0;
    app->frame_ms_next = 0;
    app->window_start = now;
    app->window_frames = 0;
    app->median_ms = 0.0;
    app->p95_ms = 0.0;
    app->fps = 0.0;
}

static void selftest_start_phase(AppState *app, int index, double now) {
    const SelfTestPhase *phase = &k_selftest_phases[index];

    app->phase = index;
    app->phase_start = now;
    app->scene_index = phase->scene;
    app->use_opaque_sprite = phase->opaque;
    app->use_large_texture = phase->large;
    app->animate_all = phase->animate_all;
    reset_frame_window(app, now);

    platform_log("selftest: phase %d/%d \"%s\" layers=%d opaque=%d large=%d animate_all=%d",
                 index + 1, SELFTEST_PHASE_COUNT, phase->name,
                 k_scene_layers[phase->scene], phase->opaque, phase->large, phase->animate_all);
}

static void selftest_finish_phase(AppState *app, const RendererStats *stats, double now) {
    if (app->phase < 0 || app->phase >= SELFTEST_MAX_PHASES) {
        return;
    }

    compute_frame_stats(app, now);

    app->phase_valid[app->phase] = 1;
    app->phase_median[app->phase] = app->median_ms;
    app->phase_p95[app->phase] = app->p95_ms;
    app->phase_fps[app->phase] = app->fps;
    app->phase_draws[app->phase] = stats->draw_calls;
    app->phase_sprites[app->phase] = stats->sprites;

    platform_log("selftest: result \"%s\" median=%.2fms p95=%.2fms fps=%.1f draws=%u sprites=%u",
                 k_selftest_phases[app->phase].name,
                 app->median_ms, app->p95_ms, app->fps,
                 stats->draw_calls, stats->sprites);
}

static void selftest_log_summary(const AppState *app) {
    int i;

    platform_log("selftest: ---- summary ----");
    for (i = 0; i < SELFTEST_PHASE_COUNT; ++i) {
        if (!app->phase_valid[i]) {
            platform_log("selftest: %-26s (no data)", k_selftest_phases[i].name);
            continue;
        }
        platform_log("selftest: %-26s median=%6.2fms p95=%6.2fms fps=%5.1f draws=%3u sprites=%3u",
                     k_selftest_phases[i].name,
                     app->phase_median[i], app->phase_p95[i], app->phase_fps[i],
                     app->phase_draws[i], app->phase_sprites[i]);
    }
}

static int load_texture(const char *path, RendererTexture **out) {
    AssetImage image;
    if (asset_load_rgba(path, &image) != 0) {
        platform_log("app: failed to load %s", path);
        return -1;
    }

    RendererTexture *texture = renderer_texture_create(image.pixels, image.width, image.height);
    asset_free(&image);
    if (!texture) {
        platform_log("app: texture upload failed for %s", path);
        return -1;
    }
    *out = texture;
    return 0;
}

static void update_state(AppState *app, const PlatformInput *in, double now, double dt) {
    float move_speed = 360.0f;

    /* Select leaves the automatic sequence and hands back manual control. The
     * edge is consumed here so it cannot also advance the scene below. */
    if (app->selftest && rising_edge(in->next_scene, &app->prev_select)) {
        app->selftest = 0;
        platform_log("selftest: aborted by user; manual control");
    }

    app->sprite_x += in->move_x * move_speed * (float)dt;
    app->sprite_y += in->move_y * move_speed * (float)dt;
    app->sprite_x = clampf(app->sprite_x, 32.0f, SCREEN_WIDTH - 32.0f);
    app->sprite_y = clampf(app->sprite_y, 32.0f, SCREEN_HEIGHT - 32.0f);

    app->user_scale = clampf(app->user_scale + in->scale_delta * (float)dt * 0.8f, 0.25f, 3.0f);
    app->user_opacity = clampf(app->user_opacity + in->opacity_delta * (float)dt, 0.0f, 1.0f);

    if (rising_edge(in->next_scene, &app->prev_select)) {
        app->scene_index = (app->scene_index + 1) % k_scene_count;
        platform_log("app: scene %d (%d layers)", app->scene_index, k_scene_layers[app->scene_index]);
    }
    if (rising_edge(in->previous_scene, &app->prev_l3)) {
        app->scene_index = (app->scene_index + k_scene_count - 1) % k_scene_count;
        platform_log("app: scene %d (%d layers)", app->scene_index, k_scene_layers[app->scene_index]);
    }
    if (rising_edge(in->toggle_debug, &app->prev_triangle)) {
        app->debug_visible = !app->debug_visible;
        platform_log("app: debug overlay %s", app->debug_visible ? "on" : "off");
    }
    if (rising_edge(in->toggle_animation, &app->prev_r3)) {
        app->animate_all = !app->animate_all;
        platform_log("app: animate_all=%d", app->animate_all);
    }
    if (rising_edge(in->toggle_texture, &app->prev_r1)) {
        app->use_opaque_sprite = !app->use_opaque_sprite;
        platform_log("app: opaque sprite=%d", app->use_opaque_sprite);
    }
    if (rising_edge(in->toggle_large_texture, &app->prev_l1)) {
        app->use_large_texture = !app->use_large_texture;
        platform_log("app: large texture layers=%d", app->use_large_texture);
    }
    if (rising_edge(in->reset_sprite, &app->prev_cross)) {
        app->sprite_x = SCREEN_WIDTH * 0.5f;
        app->sprite_y = SCREEN_HEIGHT * 0.5f;
        app->user_scale = 1.0f;
        app->user_opacity = 1.0f;
        platform_log("app: sprite transform reset");
    }

    (void)now;
}

static void draw_background(AppState *app) {
    RendererSprite bg;
    memset(&bg, 0, sizeof(bg));
    bg.x = 0.0f;
    bg.y = 0.0f;
    bg.width = SCREEN_WIDTH;
    bg.height = SCREEN_HEIGHT;
    bg.anchor_x = 0.0f;
    bg.anchor_y = 0.0f;
    bg.opacity = 1.0f;
    bg.u0 = 0.0f;
    bg.v0 = 0.0f;
    bg.u1 = 1.0f;
    bg.v1 = 1.0f;
    bg.blend = RENDERER_BLEND_NONE;
    renderer_draw_sprite(app->background, &bg);
}

static void draw_layers(AppState *app, double now) {
    int count = k_scene_layers[app->scene_index];
    double t = now - app->start_time;
    float auto_scale = 0.9f + 0.1f * sinf((float)t * 1.2f);
    float auto_opacity = 0.8f + 0.2f * sinf((float)t * 0.8f);

    RendererTexture *texture = app->use_large_texture ? app->photo
                             : (app->use_opaque_sprite ? app->sprite_opaque : app->sprite);

    if (count == 1) {
        RendererSprite sprite;
        memset(&sprite, 0, sizeof(sprite));
        sprite.x = app->sprite_x;
        sprite.y = app->sprite_y;
        sprite.width = 256.0f * app->user_scale * auto_scale;
        sprite.height = sprite.width;
        sprite.anchor_x = 0.5f;
        sprite.anchor_y = 0.5f;
        sprite.rotation_degrees = 8.0f * sinf((float)t * 0.7f);
        sprite.opacity = app->user_opacity * auto_opacity;
        sprite.u0 = 0.0f;
        sprite.v0 = 0.0f;
        sprite.u1 = 1.0f;
        sprite.v1 = 1.0f;
        sprite.blend = RENDERER_BLEND_STRAIGHT_ALPHA;
        renderer_draw_sprite(texture, &sprite);
        return;
    }

    int columns = (int)ceilf(sqrtf((float)count));
    int rows = (count + columns - 1) / columns;
    float base_size = app->use_large_texture ? 300.0f : 180.0f;
    float spacing_x = 76.0f;
    float spacing_y = 76.0f;
    float origin_x = app->sprite_x - (float)(columns - 1) * spacing_x * 0.5f;
    float origin_y = app->sprite_y - (float)(rows - 1) * spacing_y * 0.5f;

    for (int i = 0; i < count; ++i) {
        int col = i % columns;
        int row = i / columns;
        int animated = app->animate_all || (i % 5 == 0);
        float phase = (float)i * 0.37f;
        float wobble = animated ? sinf((float)t * 2.0f + phase) : 0.0f;

        RendererSprite sprite;
        memset(&sprite, 0, sizeof(sprite));
        sprite.x = origin_x + (float)col * spacing_x + wobble * 8.0f;
        sprite.y = origin_y + (float)row * spacing_y + cosf((float)t * 1.7f + phase) * 6.0f;
        sprite.width = base_size * app->user_scale * auto_scale * (1.0f + wobble * 0.08f);
        sprite.height = sprite.width;
        sprite.anchor_x = 0.5f;
        sprite.anchor_y = 0.5f;
        sprite.rotation_degrees = animated ? (float)t * 22.0f + phase * 57.0f : phase * 11.0f;
        sprite.opacity = app->user_opacity * (0.35f + 0.65f * (0.5f + 0.5f * sinf((float)t * 1.3f + phase)));
        sprite.u0 = 0.0f;
        sprite.v0 = 0.0f;
        sprite.u1 = 1.0f;
        sprite.v1 = 1.0f;
        sprite.blend = RENDERER_BLEND_STRAIGHT_ALPHA;
        renderer_draw_sprite(texture, &sprite);
    }
}

static void format_bytes(char *out, size_t out_size, size_t bytes) {
    if (bytes >= 1024u * 1024u) {
        snprintf(out, out_size, "%.1f MiB", (double)bytes / (1024.0 * 1024.0));
    } else if (bytes >= 1024u) {
        snprintf(out, out_size, "%.1f KiB", (double)bytes / 1024.0);
    } else {
        snprintf(out, out_size, "%u B", (unsigned)bytes);
    }
}

static void draw_debug_overlay(AppState *app, const RendererStats *stats, const PlatformMemoryInfo *mem) {
    char line[256];
    char tex_bytes[32];
    char ram[32];
    char cdram[32];
    char vram[32];
    char phy[32];

    format_bytes(tex_bytes, sizeof(tex_bytes), stats->texture_bytes);
    format_bytes(ram, sizeof(ram), mem->user_free);
    format_bytes(cdram, sizeof(cdram), mem->cdram_free);
    format_bytes(vram, sizeof(vram), stats->gl_vram_free);
    format_bytes(phy, sizeof(phy), stats->gl_phycont_free);

    renderer_draw_rect(10.0f, 10.0f, 620.0f, 300.0f, RENPYVITA_RGBA(0, 0, 0, 185));

    float y = 20.0f;
    const float line_height = 17.0f;
    const float scale = 1.4f;
    uint32_t white = RENPYVITA_RGBA(235, 240, 255, 255);
    uint32_t yellow = RENPYVITA_RGBA(255, 215, 100, 255);
    uint32_t green = RENPYVITA_RGBA(140, 245, 170, 255);
    uint32_t grey = RENPYVITA_RGBA(180, 190, 215, 255);

    snprintf(line, sizeof(line), "RenPy-Vita %s  [renderer spike]", RENPYVITA_VERSION);
    renderer_draw_text(22.0f, y, scale, line, yellow);
    y += line_height;

    snprintf(line, sizeof(line), "FPS %.1f  median %.2f ms  p95 %.2f ms",
             app->fps, app->median_ms, app->p95_ms);
    renderer_draw_text(22.0f, y, scale, line, green);
    y += line_height;

    snprintf(line, sizeof(line), "layers %d  sprites %u  draw calls %u  tex binds %u",
             k_scene_layers[app->scene_index], stats->sprites, stats->draw_calls, stats->texture_binds);
    renderer_draw_text(22.0f, y, scale, line, white);
    y += line_height;

    snprintf(line, sizeof(line), "submit %.2f ms  frame %u  textures %u (%s)",
             stats->submit_ms, stats->frame_index, stats->texture_count, tex_bytes);
    renderer_draw_text(22.0f, y, scale, line, white);
    y += line_height;

    snprintf(line, sizeof(line), "RAM free %s  CDRAM free %s", ram, cdram);
    renderer_draw_text(22.0f, y, scale, line, white);
    y += line_height;

    snprintf(line, sizeof(line), "GL VRAM free %s  PHYCONT free %s", vram, phy);
    renderer_draw_text(22.0f, y, scale, line, white);
    y += line_height;

    snprintf(line, sizeof(line), "scene %d/%d  %s  %s  anim=%s",
             app->scene_index + 1, k_scene_count,
             app->use_opaque_sprite ? "opaque" : "rgba",
             app->use_large_texture ? "large" : "sprite",
             app->animate_all ? "all" : "1/5");
    renderer_draw_text(22.0f, y, scale, line, yellow);
    y += line_height;

    if (app->selftest) {
        snprintf(line, sizeof(line), "selftest %d/%d: %s",
                 app->phase + 1, SELFTEST_PHASE_COUNT,
                 k_selftest_phases[app->phase].name);
    } else {
        snprintf(line, sizeof(line), "selftest: off (manual control)");
    }
    renderer_draw_text(22.0f, y, scale, line, green);
    y += line_height + 4.0f;

    renderer_draw_text(22.0f, y, scale, "Stick/D-pad: move   L/R: scale   Square/Circle: opacity", grey);
    y += line_height;
    renderer_draw_text(22.0f, y, scale, "Select/L3: layer scene   R3: animate   Cross: reset", grey);
    y += line_height;
    renderer_draw_text(22.0f, y, scale, "R1: sprite/opaque   L1: large texture   Triangle: debug", grey);
    y += line_height;
    renderer_draw_text(22.0f, y, scale, "Start: exit", grey);
}

static void log_runtime_stats(AppState *app, const RendererStats *stats, const PlatformMemoryInfo *mem) {
    char tex_bytes[32];
    char ram[32];
    char cdram[32];
    char phy[32];
    char vram[32];

    format_bytes(tex_bytes, sizeof(tex_bytes), stats->texture_bytes);
    format_bytes(ram, sizeof(ram), mem->user_free);
    format_bytes(cdram, sizeof(cdram), mem->cdram_free);
    format_bytes(phy, sizeof(phy), mem->phycont_free);
    format_bytes(vram, sizeof(vram), stats->gl_vram_free);

    platform_log("stats: fps=%.1f median=%.2fms p95=%.2fms layers=%d sprites=%u draws=%u binds=%u submit=%.2fms",
                 app->fps, app->median_ms, app->p95_ms,
                 k_scene_layers[app->scene_index], stats->sprites, stats->draw_calls,
                 stats->texture_binds, stats->submit_ms);
    platform_log("memory: textures=%u/%s ram_free=%s cdram_free=%s phycont_free=%s gl_vram_free=%s",
                 stats->texture_count, tex_bytes, ram, cdram, phy, vram);
}

/*
 * Phase 10 - .rpyc container loading.
 *
 * The milestone after python-in-app: a compiled-script container read,
 * validated and decompressed on the device by code that will later feed the
 * real Ren'Py script loader (docs/UPSTREAM_AUDIT.md section 2). The C reader
 * is cross-checked on the host against tools/rpyc (tests/host/
 * test_rpyc_reader_c.py); the device run proves the same code on hardware.
 *
 * Untrusted-data policy (D-016) applies even to our own fixtures: no
 * unpickling, no payload execution. The container structure, the bounded
 * zlib decompression and the payload's 2-byte pickle-protocol header are all
 * this phase touches. A corrupt fixture must be rejected by the reader.
 */
static int run_rpyc_phase(void)
{
    platform_log("rpyc: phase 10 start");
    int ok = 1;

    struct RpycCase {
        const char *path;
        int expect_loadable;
        const char *name;
    };
    static const struct RpycCase cases[] = {
        { "app0:assets/fixture_script.rpyc", 1, "valid" },
        { "app0:assets/fixture_script_corrupt.rpyc", 0, "corrupt" },
    };

    for (size_t i = 0; i < sizeof(cases) / sizeof(cases[0]); ++i) {
        const struct RpycCase *c = &cases[i];
        platform_log("rpyc: reading %s (%s)", c->path, c->name);

        void *data = NULL;
        size_t size = 0;
        if (platform_read_file(c->path, &data, &size) != 0) {
            platform_log("rpyc: FAIL cannot read %s", c->path);
            ok = 0;
            continue;
        }

        RpycContainer container;
        int rc = rpyc_parse((const uint8_t *)data, size, &container);
        if (rc != RPYC_OK) {
            platform_log("rpyc: FAIL parse %s: %s (%d)", c->name, rpyc_strerror(rc), rc);
            platform_free_file(data);
            ok = 0;
            continue;
        }
        platform_log("rpyc: %s: format=%s size=%u slots=%d digest=%d warnings=%d",
                     c->name,
                     container.format == RPYC_FORMAT_RPYC2 ? "rpyc2" : "legacy",
                     (unsigned)container.file_size, container.slot_count,
                     container.has_digest, container.warning_count);
        for (int s = 0; s < container.slot_count; ++s) {
            platform_log("rpyc: %s slot %u: offset=%u length=%u",
                         c->name, (unsigned)container.slots[s].slot,
                         (unsigned)container.slots[s].offset,
                         (unsigned)container.slots[s].length);
        }

        RpycSlotEntry script;
        rc = rpyc_script_slot(&container, &script);
        if (rc != RPYC_OK) {
            platform_log("rpyc: FAIL no script slot in %s", c->name);
            platform_free_file(data);
            ok = 0;
            continue;
        }

        uint8_t *payload = NULL;
        size_t payload_size = 0, trailing = 0;
        rc = rpyc_decompress_slot((const uint8_t *)data, size, &script,
                                  1u << 20, &payload, &payload_size, &trailing);
        platform_free_file(data);
        data = NULL;

        if (c->expect_loadable) {
            if (rc != RPYC_OK) {
                platform_log("rpyc: FAIL decompress %s: %s (%d)",
                             c->name, rpyc_strerror(rc), rc);
                ok = 0;
                continue;
            }
            /* Structural check only: a protocol-5 pickle starts 0x80 0x05.
             * The payload is NOT unpickled. */
            if (payload_size < 2 || payload[0] != 0x80 || payload[1] != 0x05) {
                platform_log("rpyc: FAIL %s payload is not a protocol-5 pickle stream (0x%02x 0x%02x)",
                             c->name, payload_size ? payload[0] : 0u,
                             payload_size > 1 ? payload[1] : 0u);
                free(payload);
                ok = 0;
                continue;
            }
            platform_log("rpyc: %s: slot %u decompressed to %u bytes (trailing %u), pickle-5 header verified",
                         c->name, (unsigned)script.slot,
                         (unsigned)payload_size, (unsigned)trailing);
            free(payload);
        } else {
            /* The corrupt fixture MUST be rejected. Accepting it would be a
             * validation defect, not a passing trip. */
            if (rc == RPYC_OK) {
                platform_log("rpyc: FAIL corrupt %s was accepted by the reader", c->name);
                free(payload);
                ok = 0;
                continue;
            }
            platform_log("rpyc: %s: rejected as expected: %s (%d)",
                         c->name, rpyc_strerror(rc), rc);
        }
    }

    platform_log("rpyc: RESULT: %s", ok ? "PASS" : "FAIL");
    return ok;
}

/*
 * Phase 11 - upstream Ren'Py package and whitelisted unpickling.
 *
 * Phase 10 proved the container. This phase proves the payload can reach the
 * real engine: the pinned upstream package is imported from app0:/renpy.zip,
 * renpy.object and renpy.ast load, and two synthetic payloads are unpickled
 * through the class whitelist in app0:/renpy_check.py.
 *
 *   fixture_script_ast.rpyc      must load into renpy.ast.Say/Menu;
 *   fixture_script_hostile.rpyc  would call os.system() and must be REFUSED.
 *
 * Neither fixture is game data, and no statement is executed: the test is
 * that the object graph resolves to real upstream classes and that a
 * dangerous global cannot be reached.
 */
static int run_renpy_package_phase(void)
{
    static const char *const paths[] = {
        "app0:assets/fixture_script_ast.rpyc",
        "app0:assets/fixture_script_hostile.rpyc",
    };
    static const char *const names[] = { "ast", "hostile" };
    uint8_t *payloads[2] = { NULL, NULL };
    size_t sizes[2] = { 0, 0 };
    int ok = 1;

    platform_log("renpy: phase 11 container read start");

    for (size_t i = 0; i < 2; ++i) {
        void *data = NULL;
        size_t size = 0;

        if (platform_read_file(paths[i], &data, &size) != 0) {
            platform_log("renpy: FAIL cannot read %s", paths[i]);
            ok = 0;
            break;
        }

        RpycContainer container;
        int rc = rpyc_parse((const uint8_t *)data, size, &container);
        if (rc != RPYC_OK) {
            platform_log("renpy: FAIL parse %s: %s (%d)", names[i], rpyc_strerror(rc), rc);
            platform_free_file(data);
            ok = 0;
            break;
        }

        RpycSlotEntry slot;
        rc = rpyc_script_slot(&container, &slot);
        if (rc != RPYC_OK) {
            platform_log("renpy: FAIL no script slot in %s", names[i]);
            platform_free_file(data);
            ok = 0;
            break;
        }

        size_t trailing = 0;
        rc = rpyc_decompress_slot((const uint8_t *)data, size, &slot, 1u << 20,
                                  &payloads[i], &sizes[i], &trailing);
        platform_free_file(data);
        if (rc != RPYC_OK) {
            platform_log("renpy: FAIL decompress %s: %s (%d)",
                         names[i], rpyc_strerror(rc), rc);
            ok = 0;
            break;
        }

        platform_log("renpy: %s payload %u bytes (trailing %u)",
                     names[i], (unsigned)sizes[i], (unsigned)trailing);
    }

    int package_ok = 0;
    if (ok) {
        package_ok = pyhost_renpy_selftest(payloads[0], sizes[0],
                                           payloads[1], sizes[1]);
    }

    free(payloads[0]);
    free(payloads[1]);

    platform_log("renpy: phase 11 RESULT: %s", package_ok ? "PASS" : "FAIL");
    return package_ok;
}

/*
 * Phase 12 - whole .rpyc containers through upstream renpy.script.
 *
 * Phase 11 decompressed the fixture with our own container reader and handed
 * the payload to Python. This phase hands the *entire file* to upstream's own
 * parser instead: renpy.script.Script.read_rpyc_data() finds the script slot
 * and renpy.compat.pickle.Unpickler loads it under the same whitelist.
 *
 * That is the difference between "our reader agrees with our writer" and
 * "the engine's loader accepts a container we produced". Nothing is executed
 * and no engine state is created; the checks are the slot contents and the
 * refusal of the hostile fixture.
 */
static int run_renpy_script_phase(void)
{
    static const char *const paths[] = {
        "app0:assets/fixture_script_ast.rpyc",
        "app0:assets/fixture_script_hostile.rpyc",
    };
    uint8_t *files[2] = { NULL, NULL };
    size_t sizes[2] = { 0, 0 };
    int ok = 1;

    platform_log("script: phase 12 container read start");

    for (size_t i = 0; i < 2; ++i) {
        void *data = NULL;
        size_t size = 0;

        if (platform_read_file(paths[i], &data, &size) != 0) {
            platform_log("script: FAIL cannot read %s", paths[i]);
            ok = 0;
            break;
        }

        files[i] = (uint8_t *)data;
        sizes[i] = size;
        platform_log("script: %s %u bytes raw", paths[i], (unsigned)size);
    }

    int script_ok = 0;
    if (ok) {
        script_ok = pyhost_script_selftest(files[0], sizes[0], files[1], sizes[1]);
    }

    platform_free_file(files[0]);
    platform_free_file(files[1]);

    platform_log("renpy: phase 12 RESULT: %s", script_ok ? "PASS" : "FAIL");
    return script_ok;
}

/*
 * Phase 13 - a real .rpyc, compiled by the pinned upstream parser.
 *
 * Phases 10-12 used hand-built fixtures: our reader and our writer agreed,
 * and upstream's loader accepted the result. This phase removes the "our
 * writer" step. tools/gen_real_rpyc_fixture.py runs renpy.parser on
 * tests/fixtures/game/script.rpy and writes the container with upstream's
 * pickler and static transforms, so the payload below is genuine compiler
 * output with a real Label/Say/Menu/Jump tree.
 *
 * Both slots are checked. Slot 2 is what the engine prefers (dialogue wrapped
 * in TranslateSay); slot 1 is the raw tree, which older games ship. The bomb
 * fixture is a valid container whose slot inflates to 2 MiB: with a 1 MiB cap
 * the C reader must reject it before Python sees anything.
 */
static int run_real_script_phase(void)
{
    static const char *const path = "app0:assets/fixture_game.rpyc";
    static const char *const bomb_path = "app0:assets/fixture_game_bomb.rpyc";
    static const int k_slots[] = { 2, 1 };
    static const size_t k_payload_cap = 4u * 1024u * 1024u;
    void *data = NULL;
    size_t size = 0;
    int ok = 1;

    platform_log("game: phase 13 real-script start");

    if (platform_read_file(path, &data, &size) != 0) {
        platform_log("game: FAIL cannot read %s", path);
        return 0;
    }

    RpycContainer container;
    int rc = rpyc_parse((const uint8_t *)data, size, &container);
    if (rc != RPYC_OK) {
        platform_log("game: FAIL parse %s: %s (%d)", path, rpyc_strerror(rc), rc);
        platform_free_file(data);
        return 0;
    }
    platform_log("game: %s %u bytes format=%s slots=%d digest=%d",
                 path, (unsigned)size,
                 container.format == RPYC_FORMAT_RPYC2 ? "rpyc2" : "legacy",
                 container.slot_count, container.has_digest);

    int loaded = 0;
    for (size_t i = 0; i < sizeof(k_slots) / sizeof(k_slots[0]); ++i) {
        RpycSlotEntry entry;

        if (!rpyc_find_slot(&container, (uint32_t)k_slots[i], &entry)) {
            platform_log("game: slot %d absent", k_slots[i]);
            continue;
        }

        uint8_t *payload = NULL;
        size_t payload_size = 0;
        size_t trailing = 0;

        rc = rpyc_decompress_slot((const uint8_t *)data, size, &entry,
                                  k_payload_cap, &payload, &payload_size,
                                  &trailing);
        if (rc != RPYC_OK) {
            platform_log("game: FAIL decompress slot %d: %s (%d)",
                         k_slots[i], rpyc_strerror(rc), rc);
            ok = 0;
            continue;
        }

        platform_log("game: slot %d payload %u bytes (trailing %u)",
                     k_slots[i], (unsigned)payload_size, (unsigned)trailing);
        if (!pyhost_game_script_selftest(payload, payload_size, k_slots[i])) {
            ok = 0;
        }
        free(payload);
        loaded++;
    }

    platform_free_file(data);

    if (loaded == 0) {
        platform_log("game: FAIL no script slot in %s", path);
        ok = 0;
    }

    /* Bounded-reader proof. Nothing is unpickled: the cap is enforced inside
     * rpyc_decompress_slot, before the payload exists. */
    void *bomb = NULL;
    size_t bomb_size = 0;

    if (platform_read_file(bomb_path, &bomb, &bomb_size) != 0) {
        platform_log("game: FAIL cannot read %s", bomb_path);
        ok = 0;
    } else {
        RpycContainer bomb_container;
        RpycSlotEntry entry;
        int bomb_rc = rpyc_parse((const uint8_t *)bomb, bomb_size, &bomb_container);

        if (bomb_rc == RPYC_OK) {
            bomb_rc = rpyc_script_slot(&bomb_container, &entry);
        }
        if (bomb_rc != RPYC_OK) {
            platform_log("game: FAIL bomb container: %s (%d)",
                         rpyc_strerror(bomb_rc), bomb_rc);
            ok = 0;
        } else {
            uint8_t *payload = NULL;
            size_t payload_size = 0;
            size_t trailing = 0;

            bomb_rc = rpyc_decompress_slot((const uint8_t *)bomb, bomb_size,
                                           &entry, 1u << 20, &payload,
                                           &payload_size, &trailing);
            free(payload);

            if (bomb_rc == RPYC_ERR_OVERSIZE) {
                platform_log("game: bomb rejected as expected: %s (%d)",
                             rpyc_strerror(bomb_rc), bomb_rc);
            } else {
                platform_log("game: FAIL bomb not rejected: %s (%d)",
                             rpyc_strerror(bomb_rc), bomb_rc);
                ok = 0;
            }
        }
        platform_free_file(bomb);
    }

    platform_log("game: phase 13 RESULT: %s", ok ? "PASS" : "FAIL");
    return ok;
}

#ifdef RENPYVITA_ENGINE_PHASES
static int run_engine_import_phase(void)
{
    PlatformMemoryInfo before;
    PlatformMemoryInfo after;
    double start = platform_time_seconds();
    int ok;

    /* "user ram free" is kernel memory OUTSIDE the newlib heap (128 MiB by
     * default, VitaSDK sbrk.c), so Python's allocations only show up in
     * mallinfo(): uordblks = bytes in use, arena = bytes taken from sbrk. */
    struct mallinfo heap_before;
    struct mallinfo heap_after;

    platform_get_memory_info(&before);
    heap_before = mallinfo();
    platform_log("engine: phase 14 engine-import start, user ram free=%u, heap in use=%u arena=%u",
                 (unsigned)before.user_free, (unsigned)heap_before.uordblks,
                 (unsigned)heap_before.arena);

    ok = pyhost_engine_import_selftest();

    platform_get_memory_info(&after);
    heap_after = mallinfo();
    platform_log("engine: user ram free=%u (delta %d KiB); heap in use=%u (delta %d KiB) arena=%u; %.2f s",
                 (unsigned)after.user_free,
                 (int)(((long long)after.user_free - (long long)before.user_free) / 1024),
                 (unsigned)heap_after.uordblks,
                 (int)(((long long)heap_after.uordblks - (long long)heap_before.uordblks) / 1024),
                 (unsigned)heap_after.arena,
                 platform_time_seconds() - start);
    platform_log("engine: phase 14 RESULT: %s", ok ? "PASS" : "FAIL");
    return ok;
}

static int run_gl_bridge_phase(void)
{
    struct mallinfo heap_before;
    struct mallinfo heap_after;
    double start = platform_time_seconds();
    int ok;

    heap_before = mallinfo();
    platform_log("gl: phase 15 gl-bridge start, heap in use=%u", (unsigned)heap_before.uordblks);

    ok = pyhost_gl_bridge_selftest();

    heap_after = mallinfo();
    platform_log("gl: heap in use=%u (delta %d KiB); %.2f s",
                 (unsigned)heap_after.uordblks,
                 (int)(((long long)heap_after.uordblks - (long long)heap_before.uordblks) / 1024),
                 platform_time_seconds() - start);
    platform_log("gl: phase 15 RESULT: %s", ok ? "PASS" : "FAIL");
    return ok;
}

#endif /* RENPYVITA_ENGINE_PHASES */

static int run_boot_fixture_phase(void)
{
    struct mallinfo heap_before;
    struct mallinfo heap_after;
    double start = platform_time_seconds();
    int ok;

    heap_before = mallinfo();
    platform_log("boot: phase 16 boot-fixture start, heap in use=%u", (unsigned)heap_before.uordblks);

    ok = pyhost_boot_fixture_selftest();

    heap_after = mallinfo();
    platform_log("boot: heap in use=%u arena=%u (peak arena is the high-water mark); %.2f s",
                 (unsigned)heap_after.uordblks, (unsigned)heap_after.arena,
                 platform_time_seconds() - start);
    platform_log("boot: phase 16 RESULT: %s", ok ? "PASS" : "FAIL");
    return ok;
}

/*
 * Milestone 18: run the game chosen in the picker (D-039). Python comes up
 * the same way as diagnostics phase 9 (pyhost_selftest also checks the
 * interpreter), then upstream start-up runs the game in place. One game per
 * launch (D-038): the app exits when the game quits.
 */
/* Back to the picker when a game quits normally (its own Quit, or "Exit to
 * RenPy-Vita menu" in the Select overlay; D-051). Python and Ren'Py cannot be
 * restarted inside one process, so the app starts itself again: a fresh
 * process, all memory returned, the picker first as at any launch. Clocks go
 * back to the defaults the picker uses (D-044 raised them for the game). */
/* The owner's picture (assets/splash.png) while the picker scans the games,
 * after VitaGL's logo (TEST_REPORT 7cb, 7cu). The system shows
 * sce_sys/pic0.png before the app runs; that one is black, so the order is
 * black, logo, picture, menu. */
static void show_splash(void)
{
    RendererTexture *tex = NULL;
    RendererSprite s;
    int i;

    if (load_texture("app0:assets/splash.png", &tex) != 0) {
        return;
    }
    for (i = 0; i < 2; i++) { /* both buffers: the last one stays during the scan */
        renderer_begin_frame(RENPYVITA_RGBA(0, 0, 0, 255));
        memset(&s, 0, sizeof(s));
        s.width = SCREEN_WIDTH;
        s.height = SCREEN_HEIGHT;
        s.opacity = 1.0f;
        s.u1 = 1.0f;
        s.v1 = 1.0f;
        s.blend = RENDERER_BLEND_STRAIGHT_ALPHA;
        renderer_draw_sprite(tex, &s);
        renderer_end_frame();
    }
    renderer_texture_destroy(tex);
}

static void relaunch_to_picker(void) __attribute__((noreturn));
static void relaunch_to_picker(void)
{
    int r;

    scePowerSetArmClockFrequency(333);
    scePowerSetBusClockFrequency(222);
    scePowerSetGpuClockFrequency(111);
    scePowerSetGpuXbarClockFrequency(111);
    platform_log("game: returned normally; relaunching app0:eboot.bin to the RenPy-Vita menu");
    platform_log_flush();
    handoff_mark_relaunch(); /* no VitaGL logo on the way back (7cu) */
    r = sceAppMgrLoadExec("app0:eboot.bin", NULL, NULL);
    /* On success it does not return (the process is replaced). Vita3K
     * returns 0 without relaunching. */
    sceIoRemove(HANDOFF_RELAUNCH);
    platform_log("game: sceAppMgrLoadExec returned 0x%08x without relaunching; exiting instead", (unsigned)r);
    platform_exit(0);
}

static void run_chosen_game(const GameEntry *g) __attribute__((noreturn));
static void run_chosen_game(const GameEntry *g)
{
    struct mallinfo heap;
    double start = platform_time_seconds();
    int ok;

    platform_log("game: chosen %s | %s | Ren'Py %s | base %s", g->folder, g->title,
                 g->engine_version[0] ? g->engine_version : "?", g->base);
    renderer_shutdown();
    /* Games run with the CPU at 444 MHz and the GPU at 222 MHz (D-044); the
     * picker and diagnostics keep the default clocks. */
    {
        int r = scePowerSetArmClockFrequency(444);
        scePowerSetBusClockFrequency(222);
        scePowerSetGpuClockFrequency(222);
        scePowerSetGpuXbarClockFrequency(166);
        platform_log("game: clocks CPU %d MHz, GPU %d MHz (set returned 0x%08x)", scePowerGetArmClockFrequency(),
                     scePowerGetGpuClockFrequency(), (unsigned)r);
    }
    /* Converted movies of this game (app/movie_prep.c, D-059); the launcher
     * maps Ren'Py's movie files to them (vita_launcher.py).
     * Before Python starts: os.environ is read once, at its start. */
    {
        char cache[GAME_PATH_MAX];

        snprintf(cache, sizeof(cache), "%s/%s", MOVIE_CACHE_ROOT, g->folder);
        setenv("RENPY_VITA_MOVIE_CACHE", cache, 1);
    }
    /* Ren'Py's image cache from the GPU memory free now (D-062). */
    {
        size_t vram = 0, glram = 0;
        char mb[16];
        int budget;

        renderer_vitagl_pool_free(&vram, &glram);
        budget = image_cache_budget_mb(vram, glram);
        snprintf(mb, sizeof(mb), "%d", budget);
        setenv("RENPY_VITA_IMAGE_CACHE_MB", mb, 0);
        platform_log("game: image cache %s MB (VitaGL free: vram %.1f MiB, ram %.1f MiB; minus %d MiB render target "
                     "and %d MiB reserve, within %d-%d)", getenv("RENPY_VITA_IMAGE_CACHE_MB"), vram / 1048576.0,
                     glram / 1048576.0, IMAGE_CACHE_RENDER_TARGET_MB, IMAGE_CACHE_RESERVE_MB, IMAGE_CACHE_MIN_MB,
                     IMAGE_CACHE_MAX_MB);
    }
    if (!pyhost_selftest()) {
        platform_log("game: FAIL Python did not start");
        platform_show_error_screen("Python did not start", "The embedded interpreter failed to initialise.",
                                   "See ux0:data/RenPy-Vita/log.txt.");
        platform_exit(1);
    }
    /* Touchscreen as a mouse (milestone 19, TEST_REPORT 7bq). Ren'Py blocks
     * SDL's finger events and relies on SDL turning touches into mouse
     * clicks and drags (SDL_TOUCH_MOUSE_EVENTS=1, set by Ren'Py). On the Vita,
     * SDL only does that for the panel named by SDL_HINT_VITA_TOUCH_MOUSE_DEVICE,
     * and its hint callback applies the documented default ("0", front panel)
     * only when the hint is set: unset, the device stays 0, which matches no
     * panel, and every touch was dropped (SDL 2.32.8, SDL_mouse.c). */
    SDL_SetHint(SDL_HINT_VITA_TOUCH_MOUSE_DEVICE, "0");
    /* Ren'Py's text inputs use our own keyboard integration (vita_launcher,
     * D-054); SDL's would open a second, empty dialog and append its text. */
    SDL_SetHint(SDL_HINT_ENABLE_SCREEN_KEYBOARD, "0");
    if (playtime_session_start(PICKER_PLAYTIME_FILE, g->folder, 60) != 0) {
        platform_log("game: play time will not be recorded for %s", g->folder);
    }
    ok = pyhost_boot_game(g->base);
    playtime_session_stop();
    heap = mallinfo();
    platform_log("game: heap in use=%u arena=%u; %.2f s since launch from the picker", (unsigned)heap.uordblks,
                 (unsigned)heap.arena, platform_time_seconds() - start);
    if (!ok) {
        platform_show_error_screen("The game stopped with an error", g->title,
                                   "Ren'Py's messages are in ux0:data/RenPy-Vita/log.txt.");
        platform_exit(1);
    }
    relaunch_to_picker();
}

int app_run(void) {
    AppState app;
    memset(&app, 0, sizeof(app));
    app.sprite_x = SCREEN_WIDTH * 0.5f;
    app.sprite_y = SCREEN_HEIGHT * 0.5f;
    app.user_scale = 1.0f;
    app.user_opacity = 1.0f;
    app.debug_visible = 1;
    app.start_time = platform_time_seconds();
    app.last_frame_time = app.start_time;
    app.window_start = app.start_time;

    platform_init();
    const PlatformBuildInfo *build = platform_build_info();
    platform_log("app: %s %s title=%s", build->app_name, build->app_version, build->title_id);

    /* Startup evidence first: constructors, rebase detector, module info,
     * firmware and memory. This is the part that must appear even if
     * everything below fails. */
    diagnostics_log_startup();
    {
        extern unsigned int renpyvita_heap_free_at_start;
        unsigned int _get_vita_heap_size(void);
        platform_log("heap: newlib heap %u MiB (user RAM free before it: %u MiB; SDK default 128 MiB) - D-042",
                     _get_vita_heap_size() >> 20, renpyvita_heap_free_at_start >> 20);
    }
    webp_check_log();

    PlatformMemoryInfo mem;
    platform_get_memory_info(&mem);
    platform_log("memory at launch: ram_free=%u cdram_free=%u phycont_free=%u",
                 (unsigned)mem.user_free, (unsigned)mem.cdram_free, (unsigned)mem.phycont_free);

    const char *shacccg = platform_check_shader_compiler();
    if (!shacccg) {
        platform_log("fatal: libshacccg.suprx not found in ur0:data or ux0:data");
        platform_show_error_screen(
            "libshacccg.suprx is missing",
            "VitaGL needs the console's shader compiler.",
            "Extract it to ur0:data/libshacccg.suprx. Do not redistribute it.");
        platform_exit(1);
    }
    platform_log("shader compiler: %s", shacccg);

    /* Unattended Ren'Py 7 runs hand over before VitaGL starts (D-068). */
    picker_autostart_renpy7();

    /* VitaGL's logo when the owner opens the app, not on the way back from
     * a game (TEST_REPORT 7cu). */
    renderer_set_boot_logo(!handoff_is_return());
    if (renderer_init(SCREEN_WIDTH, SCREEN_HEIGHT) != 0) {
        platform_show_error_screen(
            "VitaGL initialisation failed",
            "The graphics driver could not start.",
            "Check the log and your libshacccg.suprx installation.");
        platform_exit(1);
    }

    /* Milestone 18: the game picker comes first. The self-test sequence
     * below (renderer benchmark, phases 9-16) now runs only when chosen in
     * the picker's Options as "Run diagnostics". */
    {
        GameEntry chosen;

        show_splash();
        if (picker_run(&chosen) == PICKER_ACTION_PLAY) {
            run_chosen_game(&chosen);
        }
        platform_log("selftest: diagnostics requested from the picker");
    }

    if (load_texture("app0:assets/background.jpg", &app.background) != 0 ||
        load_texture("app0:assets/sprite.png", &app.sprite) != 0 ||
        load_texture("app0:assets/sprite_opaque.png", &app.sprite_opaque) != 0 ||
        load_texture("app0:assets/photo.jpg", &app.photo) != 0) {
        platform_show_error_screen(
            "Asset load failed",
            "A required test asset could not be decoded.",
            "See ux0:data/RenPy-Vita/log.txt for the exact path and decoder error.");
        platform_exit(1);
    }

    platform_log("app: ready; controls: stick/dpad move, L/R scale, Square/Circle opacity, Select/L3 scene, R3 animation, R1 texture, L1 large texture, Triangle debug, Start exit");

    RendererStats initial_stats = renderer_get_stats();
    platform_log("renderer: textures=%u bytes=%u", initial_stats.texture_count,
                 (unsigned)initial_stats.texture_bytes);

    /* One launch answers everything: startup evidence above, then an automatic
     * 1/10/30/60/100-layer benchmark, then a summary. Press Start to exit
     * early, or Select to drop into manual control. */
    app.selftest = 1;
    selftest_start_phase(&app, 0, platform_time_seconds());
    platform_log("selftest: automatic sequence of %d phases; Select switches to manual, Start exits",
                 SELFTEST_PHASE_COUNT);

    double last_stats_log = app.start_time;
    double last_memory_poll = app.start_time;
    int running = 1;
    int selftest_complete = 0;

    while (running) {
        PlatformInput in;
        platform_poll_input(&in);

        if (rising_edge(in.quit, &app.prev_start)) {
            running = 0;
            break;
        }

        double now = platform_time_seconds();
        double dt = now - app.last_frame_time;
        if (dt > 0.25) {
            /* Avoid a huge movement/statistics jump after a suspend or debugger pause. */
            dt = 0.0;
        }
        app.last_frame_time = now;

        update_state(&app, &in, now, dt);

        if (app.selftest && now - app.phase_start >= k_selftest_phases[app.phase].seconds) {
            RendererStats phase_stats = renderer_get_stats();
            selftest_finish_phase(&app, &phase_stats, now);

            if (app.phase + 1 >= SELFTEST_PHASE_COUNT) {
                selftest_log_summary(&app);
                app.selftest = 0;
                selftest_complete = 1;
            } else {
                selftest_start_phase(&app, app.phase + 1, now);
            }
        }

        renderer_begin_frame(RENPYVITA_RGBA(8, 10, 20, 255));
        draw_background(&app);
        draw_layers(&app, now);

        if (app.debug_visible) {
            if (now - last_memory_poll >= 1.0) {
                platform_get_memory_info(&mem);
                last_memory_poll = now;
            }
            RendererStats stats = renderer_get_stats();
            draw_debug_overlay(&app, &stats, &mem);
        }

        renderer_end_frame();

        double frame_end = platform_time_seconds();
        double frame_ms = (frame_end - now) * 1000.0;
        push_frame_time(&app, frame_ms);
        app.window_frames++;

        double stats_interval = app.selftest ? 1.0 : 2.0;
        if (frame_end - last_stats_log >= stats_interval) {
            compute_frame_stats(&app, frame_end);
            platform_get_memory_info(&mem);
            RendererStats stats = renderer_get_stats();
            log_runtime_stats(&app, &stats, &mem);
            last_stats_log = frame_end;
        }

        if (selftest_complete) {
            platform_log("selftest: finished, exiting");
            running = 0;
        }
    }

    platform_log("app: shutting down");
    renderer_texture_destroy(app.background);
    renderer_texture_destroy(app.sprite);
    renderer_texture_destroy(app.sprite_opaque);
    renderer_texture_destroy(app.photo);
    renderer_shutdown();

    /* Phase 9 — the Phase 2/4 fusion milestone: the interpreter that PASSED
     * as a standalone probe (7l) now runs in the same process as the
     * renderer that passed its own benchmark (7p). Run after the renderer is
     * shut down so nothing competes for user RAM, and before process exit so
     * a defect here cannot corrupt the benchmark evidence above. No frames
     * are drawn while it runs; the log is the record (as always). */
    platform_log("selftest: phase 9 python-in-app starting");
    int python_ok = pyhost_selftest();

    /* Phase 10 - .rpyc container on device. Runs after Python so an output
     * order in the log matches the milestone order (engine container reads
     * live downstream of the interpreter, once real loading begins). */
    platform_log("selftest: phase 10 rpyc-container starting");
    int rpyc_ok = run_rpyc_phase();

    /* Phase 11 - the real upstream package and a whitelisted unpickle. It
     * needs the interpreter phase 9 initialised, so it is skipped (and the
     * run fails) if phase 9 did not pass. */
    int renpy_ok = 0;
    if (python_ok) {
        platform_log("selftest: phase 11 renpy-package starting");
        renpy_ok = run_renpy_package_phase();
    } else {
        platform_log("selftest: phase 11 renpy-package SKIPPED (phase 9 failed)");
    }

    /* Phase 12 - upstream's own .rpyc parser. Also needs the interpreter. */
    int script_ok = 0;
    if (python_ok) {
        platform_log("selftest: phase 12 renpy-script starting");
        script_ok = run_renpy_script_phase();
    } else {
        platform_log("selftest: phase 12 renpy-script SKIPPED (phase 9 failed)");
    }

    /* Phase 13 - genuine compiler output, loaded through the bounded C
     * reader and inspected as a statement tree. */
    int real_script_ok = 0;
    if (python_ok) {
        platform_log("selftest: phase 13 real-script starting");
        real_script_ok = run_real_script_phase();
    } else {
        platform_log("selftest: phase 13 real-script SKIPPED (phase 9 failed)");
    }

    /* Phase 16 - boot the fixture game with upstream start-up. It replaces
     * phases 14 (import_all) and 15 (display + shaders) in this launch:
     * bootstrap() performs both, and upstream renpy.import_all() must run
     * only once per process (D-038). Phases 14/15 stay in the code for
     * diagnostics builds (RENPYVITA_ENGINE_PHASES). */
    int engine_ok = 1;
    int gl_ok = 1;
#ifdef RENPYVITA_ENGINE_PHASES
    if (python_ok) {
        platform_log("selftest: phase 14 engine-import starting");
        engine_ok = run_engine_import_phase();
    }
    if (engine_ok) {
        platform_log("selftest: phase 15 gl-bridge starting");
        gl_ok = run_gl_bridge_phase();
    }
    int boot_ok = 1;
#else
    int boot_ok = 0;
    if (python_ok) {
        platform_log("selftest: phase 16 boot-fixture starting (phases 14/15 covered by the boot)");
        boot_ok = run_boot_fixture_phase();
    } else {
        platform_log("selftest: phase 16 boot-fixture SKIPPED (phase 9 failed)");
    }
#endif

    platform_log("app: python phase 9 %s; rpyc phase 10 %s; renpy phase 11 %s; script phase 12 %s; real-script phase 13 %s; boot-fixture phase 16 %s; exiting",
                 python_ok ? "PASS" : "FAIL",
                 rpyc_ok ? "PASS" : "FAIL",
                 renpy_ok ? "PASS" : "FAIL",
                 script_ok ? "PASS" : "FAIL",
                 real_script_ok ? "PASS" : "FAIL",
                 boot_ok ? "PASS" : "FAIL");
    platform_exit(python_ok && rpyc_ok && renpy_ok && script_ok && real_script_ok
                  && engine_ok && gl_ok && boot_ok ? 0 : 1);
}
