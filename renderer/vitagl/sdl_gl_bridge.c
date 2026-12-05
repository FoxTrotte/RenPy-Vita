/*
 * SDL2 OpenGL entry points backed by VitaGL (D-037).
 *
 * Upstream Ren'Py (renpy/pygame/display.pyx, renpy/uguu/gl.pyx) creates its
 * window and GL context through SDL2. The vdpm SDL2 2.32.8 is built without
 * any Vita GL backend (SDL_VIDEO_VITA_PVR/PIB undefined), so
 * SDL_CreateWindow(SDL_WINDOW_OPENGL) fails with "No OpenGL support in video
 * driver". In that build the Vita video driver's CreateWindow only allocates
 * a struct and ShowWindow is a no-op: SDL never touches the display or GXM,
 * so it cannot conflict with VitaGL.
 *
 * This file is linked with -Wl,--wrap=<symbol> for every function below, so
 * every caller outside libSDL2 (Ren'Py's Cython modules) reaches these
 * versions; SDL itself is unmodified. SDL_CreateWindow strips the OPENGL
 * flag and calls the real function; every SDL_GL_* is answered from VitaGL,
 * which the app initialises once with explicit pools (D-027) and never tears
 * down. Ren'Py tolerates a window whose SDL flags lack OPENGL: its
 * Window.get_window_flags() derives OPENGL from its own gl_context.
 *
 * VitaGL has exactly one context and one 960x544 framebuffer; the "context"
 * handed out is a token for it.
 */

#include "platform/platform.h"
#include "renderer/renderer.h"
#include "renderer/vitagl/gl_unpack_emul.h"
#include "renderer/vitagl/glsl_fixup.h"

#include <SDL2/SDL.h>
#include <psp2/common_dialog.h>
#include <psp2/gxm.h>
#include <psp2/ime_dialog.h>
#include <vitaGL.h>

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

SDL_Window *__real_SDL_CreateWindow(const char *title, int x, int y, int w, int h, Uint32 flags);

static int g_context_token;            /* address used as the SDL_GLContext */
static SDL_GLContext g_context = NULL; /* non-NULL while "created" */
static SDL_Window *g_window = NULL;
static int g_swap_interval = 1;

/* Attribute store: SDL_GL_GetAttribute must return what was set, and sane
 * values for the rest. VitaGL's real framebuffer is RGBA8, no depth by
 * default for Ren'Py's purposes, double-buffered, GLES 2. */
#define BRIDGE_ATTR_COUNT ((int)SDL_GL_FLOATBUFFERS + 1)
static int g_attr[BRIDGE_ATTR_COUNT];
static int g_attr_set[BRIDGE_ATTR_COUNT];

static int bridge_default_attr(SDL_GLattr attr)
{
    switch (attr) {
    case SDL_GL_RED_SIZE:
    case SDL_GL_GREEN_SIZE:
    case SDL_GL_BLUE_SIZE:
    case SDL_GL_ALPHA_SIZE:
        return 8;
    case SDL_GL_BUFFER_SIZE:
        return 32;
    case SDL_GL_DOUBLEBUFFER:
        return 1;
    case SDL_GL_CONTEXT_MAJOR_VERSION:
        return 2;
    case SDL_GL_CONTEXT_MINOR_VERSION:
        return 0;
    case SDL_GL_CONTEXT_PROFILE_MASK:
        return SDL_GL_CONTEXT_PROFILE_ES;
    case SDL_GL_ACCELERATED_VISUAL:
        return 1;
    default:
        return 0;
    }
}

/* ---- Window surfaces (presplash, TEST_REPORT 7av) -------------------------
 *
 * Ren'Py's presplash (renpy/display/presplash.py) opens a borderless window
 * without OpenGL, blits the game's presplash image into SDL_GetWindowSurface
 * and calls SDL_UpdateWindowSurface while the engine loads. The Vita SDL
 * cannot give such a window a framebuffer (the display belongs to VitaGL),
 * so SDL_GetWindowSurface returned NULL and pygame_sdl2 dereferenced it
 * (crash in Window.create_surface, first seen with a real game).
 *
 * A window that asks for its surface (pygame's no-GL-context path) gets a
 * 32-bit software surface of the size the game asked for, presented with
 * VitaGL: uploaded as a
 * texture, scaled down to fit the screen (never up), centred on black,
 * swapped. Updates are throttled to 5 per second so a progress-bar presplash
 * does not slow loading. Destroying the window frees both. */

typedef struct {
    SDL_Window *window; /* NULL = free slot */
    int w, h;           /* size the caller asked for */
    SDL_Surface *surface;
    GLuint tex;
    double last_present;
    int logged;
} bridge_surface_window;

/* Every window the bridge creates is registered: pygame_sdl2 adds
 * SDL_WINDOW_OPENGL to all its windows (unless the renpy.pygame_AVOID_GL
 * hint is set), so the flags cannot tell the presplash from the game
 * window (TEST_REPORT 7ax). A surface is made only when one is asked for. */
#define BRIDGE_SURFACE_WINDOWS 4
static bridge_surface_window g_sw[BRIDGE_SURFACE_WINDOWS];

static bridge_surface_window *bridge_surface_window_find(SDL_Window *window)
{
    int i;

    for (i = 0; window != NULL && i < BRIDGE_SURFACE_WINDOWS; i++) {
        if (g_sw[i].window == window) {
            return &g_sw[i];
        }
    }
    return NULL;
}

static void bridge_surface_window_free(bridge_surface_window *sw)
{
    if (sw->surface != NULL) {
        SDL_FreeSurface(sw->surface);
    }
    if (sw->tex != 0) {
        glDeleteTextures(1, &sw->tex);
    }
    memset(sw, 0, sizeof(*sw));
}

static void bridge_surface_window_created(SDL_Window *window, int w, int h)
{
    bridge_surface_window *sw = bridge_surface_window_find(window);
    int i;

    for (i = 0; sw == NULL && i < BRIDGE_SURFACE_WINDOWS; i++) {
        if (g_sw[i].window == NULL) {
            sw = &g_sw[i];
        }
    }
    if (sw == NULL) {
        sw = &g_sw[0]; /* more than 4 live windows: recycle the oldest slot */
    }
    bridge_surface_window_free(sw);
    sw->window = window;
    sw->w = w > 0 ? w : 1;
    sw->h = h > 0 ? h : 1;
}

SDL_Surface *__real_SDL_GetWindowSurface(SDL_Window *window);
int __real_SDL_UpdateWindowSurface(SDL_Window *window);
int __real_SDL_UpdateWindowSurfaceRects(SDL_Window *window, const SDL_Rect *rects, int numrects);
void __real_SDL_DestroyWindow(SDL_Window *window);

SDL_Surface *__wrap_SDL_GetWindowSurface(SDL_Window *window)
{
    bridge_surface_window *sw = bridge_surface_window_find(window);

    if (sw == NULL) {
        return __real_SDL_GetWindowSurface(window);
    }
    if (sw->surface == NULL) {
        /* ABGR8888 is R,G,B,A in memory on the little-endian Vita: GL_RGBA. */
        sw->surface = SDL_CreateRGBSurfaceWithFormat(0, sw->w, sw->h, 32, SDL_PIXELFORMAT_ABGR8888);
        platform_log("glbridge: window surface %dx%d for window %p (presplash) -> %p", sw->w, sw->h, (void *)window,
                     (void *)sw->surface);
        if (sw->surface != NULL) {
            SDL_FillRect(sw->surface, NULL, 0);
        } else {
            SDL_SetError("RenPy-Vita: no memory for a %dx%d window surface", sw->w, sw->h);
        }
    }
    return sw->surface;
}

static int bridge_present_surface(bridge_surface_window *sw)
{
    int scr_w = 960, scr_h = 544, max_tex = 0;
    float scale, dw, dh, x0, y0;
    double now = platform_time_seconds();

    if (sw->surface == NULL) {
        return SDL_SetError("no window surface");
    }
    if (sw->last_present != 0.0 && now - sw->last_present < 0.2) {
        return 0;
    }
    sw->last_present = now;
    renderer_vitagl_alive(&scr_w, &scr_h);
    glGetIntegerv(GL_MAX_TEXTURE_SIZE, &max_tex);
    if (sw->w > max_tex || sw->h > max_tex) {
        if (!sw->logged) {
            platform_log("glbridge: presplash %dx%d exceeds the %d texture limit; not shown", sw->w, sw->h, max_tex);
            sw->logged = 1;
        }
        return 0;
    }

    glBindFramebuffer(GL_FRAMEBUFFER, 0);
    glUseProgram(0);
    if (sw->tex == 0) {
        glGenTextures(1, &sw->tex);
        glBindTexture(GL_TEXTURE_2D, sw->tex);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
        glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, sw->w, sw->h, 0, GL_RGBA, GL_UNSIGNED_BYTE, sw->surface->pixels);
    } else {
        glBindTexture(GL_TEXTURE_2D, sw->tex);
        glTexSubImage2D(GL_TEXTURE_2D, 0, 0, 0, sw->w, sw->h, GL_RGBA, GL_UNSIGNED_BYTE, sw->surface->pixels);
    }

    scale = (float)scr_w / (float)sw->w;
    if ((float)scr_h / (float)sw->h < scale) {
        scale = (float)scr_h / (float)sw->h;
    }
    if (scale > 1.0f) {
        scale = 1.0f;
    }
    dw = (float)sw->w * scale;
    dh = (float)sw->h * scale;
    x0 = ((float)scr_w - dw) * 0.5f;
    y0 = ((float)scr_h - dh) * 0.5f;

    glViewport(0, 0, scr_w, scr_h);
    glClearColor(0.0f, 0.0f, 0.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    glMatrixMode(GL_PROJECTION);
    glLoadIdentity();
    glOrtho(0, scr_w, scr_h, 0, -1, 1);
    glMatrixMode(GL_MODELVIEW);
    glLoadIdentity();
    glEnable(GL_TEXTURE_2D);
    glEnable(GL_BLEND);
    glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA);
    glBegin(GL_QUADS);
    glColor4ub(255, 255, 255, 255);
    glTexCoord2f(0, 0);
    glVertex2f(x0, y0);
    glTexCoord2f(1, 0);
    glVertex2f(x0 + dw, y0);
    glTexCoord2f(1, 1);
    glVertex2f(x0 + dw, y0 + dh);
    glTexCoord2f(0, 1);
    glVertex2f(x0, y0 + dh);
    glEnd();
    glDisable(GL_BLEND);
    glDisable(GL_TEXTURE_2D);
    glBindTexture(GL_TEXTURE_2D, 0);
    vglSwapBuffers(GL_FALSE);
    if (!sw->logged) {
        platform_log("glbridge: presplash %dx%d shown at %.0fx%.0f", sw->w, sw->h, dw, dh);
        sw->logged = 1;
    }
    return 0;
}

int __wrap_SDL_UpdateWindowSurface(SDL_Window *window)
{
    bridge_surface_window *sw = bridge_surface_window_find(window);

    if (sw != NULL && sw->surface != NULL) {
        return bridge_present_surface(sw);
    }
    return __real_SDL_UpdateWindowSurface(window);
}

int __wrap_SDL_UpdateWindowSurfaceRects(SDL_Window *window, const SDL_Rect *rects, int numrects)
{
    bridge_surface_window *sw = bridge_surface_window_find(window);

    if (sw != NULL && sw->surface != NULL) {
        return bridge_present_surface(sw);
    }
    return __real_SDL_UpdateWindowSurfaceRects(window, rects, numrects);
}

void __wrap_SDL_DestroyWindow(SDL_Window *window)
{
    bridge_surface_window *sw = bridge_surface_window_find(window);

    if (sw != NULL) {
        bridge_surface_window_free(sw);
    }
    __real_SDL_DestroyWindow(window);
}

SDL_Window *__wrap_SDL_CreateWindow(const char *title, int x, int y, int w, int h, Uint32 flags)
{
    SDL_Window *window;

    int vw = 960, vh = 544;

    /* The Vita has one fixed display and VitaGL one framebuffer: whatever
     * size is requested (Ren'Py asks for its virtual size, e.g. 1280x720),
     * the window is the screen, so window size == drawable size and Ren'Py's
     * mouse/touch scaling stays 1:1. */
    renderer_vitagl_alive(&vw, &vh);
    window = __real_SDL_CreateWindow(title, x, y, vw, vh, flags & ~(Uint32)SDL_WINDOW_OPENGL);
    platform_log("glbridge: SDL_CreateWindow requested %dx%d, created %dx%d, flags=0x%08x (OPENGL %s) -> %p",
                 w, h, vw, vh, (unsigned)flags,
                 (flags & SDL_WINDOW_OPENGL) ? "stripped, served by VitaGL" : "not requested",
                 (void *)window);
    if (window != NULL) {
        bridge_surface_window_created(window, w, h);
    }
    return window;
}

/* Ren'Py's presplash asks for a shaped window when its image has a
 * transparent corner. The Vita SDL has no shaper (SDL_CreateShapedWindow
 * destroys the window and returns NULL); the screen is one opaque display
 * anyway, so a plain window is served and the shape is ignored. */
SDL_Window *__wrap_SDL_CreateShapedWindow(const char *title, unsigned int x, unsigned int y, unsigned int w,
                                          unsigned int h, Uint32 flags)
{
    platform_log("glbridge: SDL_CreateShapedWindow %ux%u served as a plain window (no shaped windows on the Vita)",
                 w, h);
    return __wrap_SDL_CreateWindow(title, (int)x, (int)y, (int)w, (int)h, flags);
}

int __wrap_SDL_SetWindowShape(SDL_Window *window, SDL_Surface *shape, SDL_WindowShapeMode *shape_mode)
{
    (void)window;
    (void)shape;
    (void)shape_mode;
    return 0;
}

int __wrap_SDL_GL_LoadLibrary(const char *path)
{
    (void)path;
    return 0; /* VitaGL is linked statically. */
}

void __wrap_SDL_GL_UnloadLibrary(void)
{
}

/* ---- Colour renderbuffers (TEST_REPORT 7ah) ------------------------------
 *
 * GLES 2 framebuffers may take their colour from a renderbuffer, and Ren'Py's
 * GL2Draw.init_fbo does exactly that: every texture load and every
 * render-to-texture draws into an FBO whose COLOR_ATTACHMENT0 is a
 * glRenderbufferStorage(GL_RGBA8) renderbuffer, then glCopyTexImage2D's out.
 * Pinned VitaGL (e119b3ec) renderbuffers are depth/stencil only:
 * glRenderbufferStorage rejects colour formats and glFramebufferRenderbuffer
 * rejects GL_COLOR_ATTACHMENT0 (GL_INVALID_ENUM, no effect), leaving an FBO
 * without colour that scene_reset() then dereferences (fb->tex == NULL).
 *
 * VitaGL does support texture colour attachments, so a colour renderbuffer is
 * served as a texture of the same size: storage creates it, attaching
 * attaches it, deleting deletes it. Depth/stencil renderbuffers go to VitaGL
 * untouched. Ren'Py reaches GL only through SDL_GL_GetProcAddress (uguu), so
 * handing these three entry points out here covers every caller. */

#define BRIDGE_COLOR_RB_MAX 16

typedef struct {
    GLuint rb;  /* VitaGL renderbuffer name; 0 = free slot */
    GLuint tex; /* backing texture */
    GLsizei w, h;
} bridge_color_rb;

static bridge_color_rb g_color_rb[BRIDGE_COLOR_RB_MAX];

static bridge_color_rb *bridge_color_rb_find(GLuint rb)
{
    int i;

    if (rb == 0) {
        return NULL;
    }
    for (i = 0; i < BRIDGE_COLOR_RB_MAX; i++) {
        if (g_color_rb[i].rb == rb) {
            return &g_color_rb[i];
        }
    }
    return NULL;
}

static int bridge_is_color_format(GLenum fmt)
{
    switch (fmt) {
    case GL_RGBA4:
    case GL_RGB5_A1:
#ifdef GL_RGB565
    case GL_RGB565:
#endif
    case GL_RGBA8:
    case GL_RGB8:
    case GL_RGBA:
    case GL_RGB:
        return 1;
    default:
        return 0;
    }
}

/* Depth renderbuffers are not allocated (TEST_REPORT 7bj, D-045): Ren'Py
 * attaches one of its FBO's size, but only 3D stage drawing (gl_depth) uses
 * depth. At the 2048 texture cap it would cost 16 MiB of the 96 MiB CDRAM
 * pool. Storage and attachment become no-ops; the FBO has colour only. */
static int bridge_is_depth_format(GLenum fmt)
{
    switch (fmt) {
    case GL_DEPTH_COMPONENT:
    case GL_DEPTH_COMPONENT16:
    case GL_DEPTH_COMPONENT24:
    case GL_DEPTH_COMPONENT32:
    case GL_DEPTH24_STENCIL8:
    case GL_STENCIL_INDEX8:
        return 1;
    default:
        return 0;
    }
}

static void bridge_glRenderbufferStorage(GLenum target, GLenum internalformat, GLsizei width, GLsizei height)
{
    GLint bound_rb = 0, bound_tex = 0;
    bridge_color_rb *slot;
    int i;

    if (target == GL_RENDERBUFFER && bridge_is_depth_format(internalformat)) {
        static int logged;
        if (!logged) {
            logged = 1;
            platform_log("glbridge: depth renderbuffer %dx%d (format 0x%04x) not allocated: Ren'Py's 2D drawing does "
                         "not use depth (3D stage gl_depth unsupported, D-045)",
                         (int)width, (int)height, (unsigned)internalformat);
        }
        return;
    }
    if (target != GL_RENDERBUFFER || !bridge_is_color_format(internalformat)) {
        glRenderbufferStorage(target, internalformat, width, height);
        return;
    }
    glGetIntegerv(GL_RENDERBUFFER_BINDING, &bound_rb);
    if (bound_rb == 0) {
        platform_log("glbridge: colour glRenderbufferStorage with no renderbuffer bound; ignored");
        return;
    }
    slot = bridge_color_rb_find((GLuint)bound_rb);
    for (i = 0; slot == NULL && i < BRIDGE_COLOR_RB_MAX; i++) {
        if (g_color_rb[i].rb == 0) {
            slot = &g_color_rb[i];
            slot->rb = (GLuint)bound_rb;
            slot->tex = 0;
        }
    }
    if (slot == NULL) {
        platform_log("glbridge: FAIL more than %d colour renderbuffers", BRIDGE_COLOR_RB_MAX);
        return;
    }
    glGetIntegerv(GL_TEXTURE_BINDING_2D, &bound_tex);
    if (slot->tex == 0) {
        glGenTextures(1, &slot->tex);
    }
    glBindTexture(GL_TEXTURE_2D, slot->tex);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, width, height, 0, GL_RGBA, GL_UNSIGNED_BYTE, NULL);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
    glBindTexture(GL_TEXTURE_2D, (GLuint)bound_tex);
    slot->w = width;
    slot->h = height;
    platform_log("glbridge: colour renderbuffer 0x%08x %dx%d (format 0x%04x) served by texture %u",
                 (unsigned)bound_rb, (int)width, (int)height, (unsigned)internalformat, (unsigned)slot->tex);
}

/* ---- Readback row origin in framebuffer objects (TEST_REPORT 7bd) ---------
 *
 * Pinned VitaGL stores FBO colour "flipped": glViewport maps GL y = 0 to
 * memory row 0 (misc.c glViewport, !HAVE_UNFLIPPED_FBOS). Its glReadPixels
 * for an FBO, however, starts at row (fb->height - (y + h)) (framebuffers.c),
 * the formula for top-down storage. The two agree only when y + h equals the
 * FBO height. Ren'Py renders each image (and render-to-texture) into a
 * 1024x1024 FBO with a smaller viewport, then glCopyTexImage2D's the
 * bottom-left w x h: VitaGL copied the wrong rows (garbled bands on device,
 * empty in Vita3K). The bridge passes y' = H - h - y, so VitaGL's formula
 * lands on row y, and serves glCopyTexImage2D (which VitaGL implements with
 * its internal glReadPixels) through the corrected read. H is the height of
 * the colour attachment, known for every FBO Ren'Py builds (colour comes from
 * the renderbuffers above). */

#define BRIDGE_FBO_MAX 16

static struct {
    GLint fbo;
    GLsizei height;
} g_fbo_height[BRIDGE_FBO_MAX];

static void bridge_fbo_set_height(GLint fbo, GLsizei h)
{
    int i, free_slot = -1;

    for (i = 0; i < BRIDGE_FBO_MAX; i++) {
        if (g_fbo_height[i].fbo == fbo) {
            g_fbo_height[i].height = h;
            return;
        }
        if (g_fbo_height[i].fbo == 0 && free_slot < 0) {
            free_slot = i;
        }
    }
    if (free_slot >= 0) {
        g_fbo_height[free_slot].fbo = fbo;
        g_fbo_height[free_slot].height = h;
    }
}

static GLsizei bridge_bound_fbo_height(void)
{
    GLint fbo = 0;
    int i;

    glGetIntegerv(GL_FRAMEBUFFER_BINDING, &fbo);
    for (i = 0; fbo != 0 && i < BRIDGE_FBO_MAX; i++) {
        if (g_fbo_height[i].fbo == fbo) {
            return g_fbo_height[i].height;
        }
    }
    return 0;
}

static void bridge_glReadPixels(GLint x, GLint y, GLsizei w, GLsizei h, GLenum format, GLenum type, void *data)
{
    GLsizei fb_h = bridge_bound_fbo_height();

    /* No pixel-pack buffers here (VitaGL has none), so NULL is a failed
     * malloc of the caller: VitaGL would copy the pixels into it (Ren'Py's
     * save screenshot with the heap full, TEST_REPORT 7dl). */
    if (data == NULL) {
        static unsigned s_null_reads;

        if (s_null_reads++ < 5) {
            platform_log("glbridge: glReadPixels %dx%d into NULL (out of memory?) skipped", (int)w, (int)h);
        }
        return;
    }
    if (fb_h > 0) {
        y = fb_h - h - y;
    }
    glReadPixels(x, y, w, h, format, type, data);
}

static double gl_timed_begin(const char *name);
static void gl_timed_end(const char *name, double t0, const char *detail);

static void bridge_glCopyTexImage2D(GLenum target, GLint level, GLenum internalformat, GLint x, GLint y,
                                    GLsizei w, GLsizei h, GLint border)
{
    void *tmp;
    double t0;
    char detail[32];

    if (w <= 0 || h <= 0) {
        glCopyTexImage2D(target, level, internalformat, x, y, w, h, border);
        return;
    }
    tmp = bigbuf_get((size_t)w * (size_t)h * 4); /* reused: heap fragmentation, 7bl */
    if (tmp == NULL) {
        platform_log("glbridge: FAIL out of memory for a %dx%d glCopyTexImage2D", (int)w, (int)h);
        return;
    }
    t0 = gl_timed_begin("glCopyTexImage2D");
    bridge_glReadPixels(x, y, w, h, GL_RGBA, GL_UNSIGNED_BYTE, tmp);
    glTexImage2D(target, level, (GLint)internalformat, w, h, border, GL_RGBA, GL_UNSIGNED_BYTE, tmp);
    bigbuf_put(tmp);
    snprintf(detail, sizeof(detail), " %dx%d", (int)w, (int)h);
    gl_timed_end("glCopyTexImage2D", t0, detail);
}

/* ---- Odd viewport sizes (TEST_REPORT 7bf, 7bk) ------------------------------
 *
 * Pinned VitaGL computed the viewport half extents with integer shifts, so an
 * odd-sized viewport covered one pixel less (a line at the right/bottom of
 * sprites). 7bf corrected it here, after glViewport; but VitaGL re-applies its
 * own viewport after glClear, scissor updates and framebuffer changes, which
 * undid the correction for Ren'Py's render-to-texture path (glViewport then
 * glClear). Since D-046 VitaGL itself is patched
 * (tests/device/renpy_native/vitagl_patches/0001), so no override is needed. */

/* ---- Slow GL calls (TEST_REPORT 7bk) -----------------------------------------
 *
 * The 18l freezes (10-24 s, GIL held, main thread inside Ren'Py's drawing)
 * need to be pinned to a call. The calls that can block for long (allocation
 * with VitaGL's 1 s garbage-collector retries, GPU waits, uploads) are timed;
 * anything over GL_SLOW_SECONDS is logged with its duration. While a timed
 * call runs, renpyvita_gl_busy() names it for the hang watchdog. */
#define GL_SLOW_SECONDS 0.25

static const char *volatile g_gl_busy_name;
static volatile double g_gl_busy_since;

const char *renpyvita_gl_busy(double *since)
{
    const char *name = g_gl_busy_name;

    if (name != NULL && since != NULL) {
        *since = g_gl_busy_since;
    }
    return name;
}

static double gl_timed_begin(const char *name)
{
    double t0 = platform_time_seconds();

    g_gl_busy_since = t0;
    g_gl_busy_name = name;
    return t0;
}

static void gl_timed_end(const char *name, double t0, const char *detail)
{
    double dt = platform_time_seconds() - t0;

    g_gl_busy_name = NULL;
    if (dt > GL_SLOW_SECONDS) {
        platform_log("glbridge: slow %s%s took %.0f ms", name, detail ? detail : "", dt * 1000.0);
    }
}

#define BRIDGE_TIMED(name, params, args)            \
    static void (*real_##name) params;              \
    static void timed_##name params                 \
    {                                               \
        double t0 = gl_timed_begin(#name);          \
        real_##name args;                           \
        gl_timed_end(#name, t0, NULL);              \
    }

BRIDGE_TIMED(glClear, (GLbitfield mask), (mask))
BRIDGE_TIMED(glDrawArrays, (GLenum mode, GLint first, GLsizei count), (mode, first, count))
BRIDGE_TIMED(glDrawElements, (GLenum mode, GLsizei count, GLenum type, const void *indices),
             (mode, count, type, indices))
BRIDGE_TIMED(glFinish, (void), ())
BRIDGE_TIMED(glFlush, (void), ())
BRIDGE_TIMED(glDeleteTextures, (GLsizei n, const GLuint *textures), (n, textures))
BRIDGE_TIMED(glGenerateMipmap, (GLenum target), (target))
BRIDGE_TIMED(glBindFramebuffer, (GLenum target, GLuint fb), (target, fb))
BRIDGE_TIMED(glUseProgram, (GLuint program), (program))

/* Uploads name their size. */
static void (*real_glTexImage2D)(GLenum, GLint, GLint, GLsizei, GLsizei, GLint, GLenum, GLenum, const void *);
static void timed_glTexImage2D(GLenum target, GLint level, GLint internal, GLsizei w, GLsizei h, GLint border,
                               GLenum format, GLenum type, const void *pixels)
{
    double t0 = gl_timed_begin("glTexImage2D");
    char detail[32];

    real_glTexImage2D(target, level, internal, w, h, border, format, type, pixels);
    snprintf(detail, sizeof(detail), " %dx%d", (int)w, (int)h);
    gl_timed_end("glTexImage2D", t0, detail);
}

static const struct {
    const char *name;
    void **real;
    void *timed;
} k_gl_timed[] = {
    {"glClear", (void **)&real_glClear, (void *)timed_glClear},
    {"glDrawArrays", (void **)&real_glDrawArrays, (void *)timed_glDrawArrays},
    {"glDrawElements", (void **)&real_glDrawElements, (void *)timed_glDrawElements},
    {"glFinish", (void **)&real_glFinish, (void *)timed_glFinish},
    {"glFlush", (void **)&real_glFlush, (void *)timed_glFlush},
    {"glDeleteTextures", (void **)&real_glDeleteTextures, (void *)timed_glDeleteTextures},
    {"glGenerateMipmap", (void **)&real_glGenerateMipmap, (void *)timed_glGenerateMipmap},
    {"glGenerateMipmapEXT", (void **)&real_glGenerateMipmap, (void *)timed_glGenerateMipmap},
    {"glBindFramebuffer", (void **)&real_glBindFramebuffer, (void *)timed_glBindFramebuffer},
    {"glBindFramebufferEXT", (void **)&real_glBindFramebuffer, (void *)timed_glBindFramebuffer},
    {"glUseProgram", (void **)&real_glUseProgram, (void *)timed_glUseProgram},
    {"glTexImage2D", (void **)&real_glTexImage2D, (void *)timed_glTexImage2D},
};

/* fn: what the lookup found for proc; returns the timed wrapper instead when
 * proc is one of k_gl_timed. */
static void *bridge_gl_timed(const char *proc, void *fn)
{
    size_t i;

    if (fn == NULL) {
        return NULL;
    }
    for (i = 0; i < sizeof(k_gl_timed) / sizeof(k_gl_timed[0]); i++) {
        if (strcmp(proc, k_gl_timed[i].name) == 0) {
            *k_gl_timed[i].real = fn;
            return k_gl_timed[i].timed;
        }
    }
    return fn;
}

static void bridge_glFramebufferRenderbuffer(GLenum target, GLenum attachment, GLenum renderbuffertarget, GLuint rb)
{
    bridge_color_rb *slot;

    if (attachment == GL_DEPTH_ATTACHMENT || attachment == GL_STENCIL_ATTACHMENT ||
        attachment == GL_DEPTH_STENCIL_ATTACHMENT) {
        return; /* no depth storage was allocated (bridge_glRenderbufferStorage) */
    }
    if (attachment != GL_COLOR_ATTACHMENT0) {
        glFramebufferRenderbuffer(target, attachment, renderbuffertarget, rb);
        return;
    }
    slot = bridge_color_rb_find(rb);
    if (rb != 0 && slot == NULL) {
        platform_log("glbridge: colour attach of renderbuffer 0x%08x without storage; ignored", (unsigned)rb);
        return;
    }
    glFramebufferTexture2D(target, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, slot ? slot->tex : 0, 0);
    {
        GLint fbo = 0;
        glGetIntegerv(GL_FRAMEBUFFER_BINDING, &fbo);
        if (fbo != 0) {
            bridge_fbo_set_height(fbo, slot ? slot->h : 0);
        }
    }
}

static void bridge_glDeleteRenderbuffers(GLsizei n, const GLuint *ids)
{
    GLsizei i;

    for (i = 0; ids != NULL && i < n; i++) {
        bridge_color_rb *slot = bridge_color_rb_find(ids[i]);
        if (slot != NULL) {
            if (slot->tex != 0) {
                glDeleteTextures(1, &slot->tex);
            }
            memset(slot, 0, sizeof(*slot));
        }
    }
    glDeleteRenderbuffers(n, ids);
}

/* glGetFloatv(GL_VIEWPORT): pinned VitaGL answers it only through
 * glGetIntegerv and leaves the array untouched otherwise; Ren'Py's
 * u_viewport uniform reads it this way (gl2uniform ViewportGetter), so a
 * shader using it got stack garbage (TEST_REPORT 7ay). */
static void bridge_glGetFloatv(GLenum pname, GLfloat *data)
{
    if (pname == GL_VIEWPORT && data != NULL) {
        GLint v[4] = {0, 0, 0, 0};
        int i;

        glGetIntegerv(GL_VIEWPORT, v);
        for (i = 0; i < 4; i++) {
            data[i] = (GLfloat)v[i];
        }
        return;
    }
    glGetFloatv(pname, data);
}

/* Shader compile cost (TEST_REPORT 7bj): every new combination of Ren'Py
 * shader parts is compiled at run time by the console's compiler; frames of
 * 20 s were spent in gl2shadercache.get. Logs each slow compile/link and a
 * running total. */
static unsigned g_shader_count;
static double g_shader_seconds;

static void bridge_shader_timed(const char *what, GLuint obj, double t0)
{
    double dt = platform_time_seconds() - t0;

    g_shader_count++;
    g_shader_seconds += dt;
    if (dt > 0.1) {
        platform_log("glbridge: %s %u took %.0f ms (shader work so far: %u calls, %.1f s)", what, obj, dt * 1000.0,
                     g_shader_count, g_shader_seconds);
    }
}

static void bridge_glCompileShader(GLuint shader)
{
    double t0 = platform_time_seconds();
    glCompileShader(shader);
    bridge_shader_timed("glCompileShader", shader, t0);
}

/* A program that does not link is logged here; Ren'Py 8 then logs the
 * shader's name and source and raises ShaderError. VitaGL compiles GLSL
 * inside glLinkProgram (VGL_MODE_POSTPONED), so a compile error shows up as
 * a link failure; the compiler's own "Shader Compiler: E]" lines come
 * through stall_diag.c. Before vitagl_patches/0004 VitaGL crashed instead
 * (TEST_REPORT 7di). */
static void bridge_glLinkProgram(GLuint program)
{
    double t0 = platform_time_seconds();
    GLint status = GL_FALSE;

    glLinkProgram(program);
    bridge_shader_timed("glLinkProgram", program, t0);
    glGetProgramiv(program, GL_LINK_STATUS, &status);
    if (status != GL_TRUE) {
        platform_log("glbridge: program %u did not link: VitaGL's GLSL translation or the console's shader "
                     "compiler rejected one of its shaders (see the Shader Compiler lines above)", program);
    }
}

/* glShaderSource through glsl_fixup_source (.p/.q swizzles VitaGL's Cg
 * translation lacks, TEST_REPORT 7di). The pieces are joined into one
 * string, as VitaGL does itself. */
static unsigned g_shader_fixups;

static void bridge_glShaderSource(GLuint shader, GLsizei count, const GLchar *const *string, const GLint *length)
{
    size_t total = 0, at = 0, piece;
    char *joined, *fixed;
    unsigned swizzles = 0;
    GLsizei i;

    if (count <= 0 || string == NULL) {
        glShaderSource(shader, count, string, length);
        return;
    }
    for (i = 0; i < count; i++) {
        total += (length != NULL && length[i] >= 0) ? (size_t)length[i] : strlen(string[i]);
    }
    joined = (char *)malloc(total + 1);
    if (joined == NULL) {
        glShaderSource(shader, count, string, length);
        return;
    }
    for (i = 0; i < count; i++) {
        piece = (length != NULL && length[i] >= 0) ? (size_t)length[i] : strlen(string[i]);
        memcpy(joined + at, string[i], piece);
        at += piece;
    }
    joined[total] = '\0';
    fixed = glsl_fixup_source(joined, total, &swizzles);
    if (fixed != NULL) {
        const GLchar *one = fixed;
        g_shader_fixups++;
        if (g_shader_fixups <= 20) {
            platform_log("glbridge: shader %u: %u .stpq swizzle(s) rewritten as .xyzw (VitaGL's Cg translation "
                         "has no .p/.q; %u shader(s) so far)", shader, swizzles, g_shader_fixups);
        }
        glShaderSource(shader, 1, &one, NULL);
        free(fixed);
    } else {
        glShaderSource(shader, count, string, length);
    }
    free(joined);
}

static void *bridge_gl_override(const char *proc)
{
    if (strcmp(proc, "glShaderSource") == 0) {
        return (void *)bridge_glShaderSource;
    }
    if (strcmp(proc, "glCompileShader") == 0) {
        return (void *)bridge_glCompileShader;
    }
    if (strcmp(proc, "glLinkProgram") == 0) {
        return (void *)bridge_glLinkProgram;
    }
    if (strcmp(proc, "glGetFloatv") == 0) {
        return (void *)bridge_glGetFloatv;
    }
    if (strcmp(proc, "glReadPixels") == 0) {
        return (void *)bridge_glReadPixels;
    }
    if (strcmp(proc, "glCopyTexImage2D") == 0 || strcmp(proc, "glCopyTexImage2DEXT") == 0) {
        return (void *)bridge_glCopyTexImage2D;
    }
    if (strcmp(proc, "glRenderbufferStorage") == 0 || strcmp(proc, "glRenderbufferStorageEXT") == 0) {
        return (void *)bridge_glRenderbufferStorage;
    }
    if (strcmp(proc, "glFramebufferRenderbuffer") == 0 || strcmp(proc, "glFramebufferRenderbufferEXT") == 0) {
        return (void *)bridge_glFramebufferRenderbuffer;
    }
    if (strcmp(proc, "glDeleteRenderbuffers") == 0 || strcmp(proc, "glDeleteRenderbuffersEXT") == 0) {
        return (void *)bridge_glDeleteRenderbuffers;
    }
    return NULL;
}

void *__wrap_SDL_GL_GetProcAddress(const char *proc)
{
    /* Pixel-unpack buffers / UNPACK_ROW_LENGTH: gl_unpack_emul.c (7ap). */
    void *fn = proc ? bridge_gl_override(proc) : NULL;

    if (proc && fn == NULL) {
        fn = unpack_emul_override(proc);
    }

    if (proc && fn == NULL) {
        fn = vglGetProcAddress(proc);
    }
    if (proc) {
        fn = bridge_gl_timed(proc, fn);
    }

    /* Ren'Py asks for many optional and alias names (glFooARB); a NULL here
     * is normal. The authoritative check is
     * renpy.uguu.gl.check_missing_functions(required_functions). */
    if (fn == NULL) {
        SDL_SetError("VitaGL does not provide %s", proc ? proc : "(null)");
    }
    return fn;
}

SDL_bool __wrap_SDL_GL_ExtensionSupported(const char *extension)
{
    const char *list = (const char *)glGetString(GL_EXTENSIONS);
    size_t len;
    const char *p;

    if (!extension || !list || !*extension) {
        return SDL_FALSE;
    }
    len = strlen(extension);
    for (p = list; (p = strstr(p, extension)) != NULL; p += len) {
        if ((p == list || p[-1] == ' ') && (p[len] == ' ' || p[len] == '\0')) {
            return SDL_TRUE;
        }
    }
    return SDL_FALSE;
}

int __wrap_SDL_GL_SetAttribute(SDL_GLattr attr, int value)
{
    unsigned idx = (unsigned)attr;

    if (idx >= (unsigned)BRIDGE_ATTR_COUNT) {
        return SDL_SetError("Unknown OpenGL attribute %u", idx);
    }
    g_attr[idx] = value;
    g_attr_set[idx] = 1;
    return 0;
}

int __wrap_SDL_GL_GetAttribute(SDL_GLattr attr, int *value)
{
    if (value == NULL) {
        return SDL_InvalidParamError("value");
    }
    if ((unsigned)attr >= (unsigned)BRIDGE_ATTR_COUNT) {
        *value = 0;
        return SDL_SetError("Unknown OpenGL attribute %u", (unsigned)attr);
    }
    /* What was requested is not necessarily what VitaGL provides; report the
     * real framebuffer for the colour/buffer attributes. */
    switch (attr) {
    case SDL_GL_RED_SIZE:
    case SDL_GL_GREEN_SIZE:
    case SDL_GL_BLUE_SIZE:
    case SDL_GL_ALPHA_SIZE:
    case SDL_GL_BUFFER_SIZE:
    case SDL_GL_DOUBLEBUFFER:
    case SDL_GL_CONTEXT_PROFILE_MASK:
    case SDL_GL_CONTEXT_MAJOR_VERSION:
    case SDL_GL_CONTEXT_MINOR_VERSION:
        *value = bridge_default_attr(attr);
        return 0;
    default:
        *value = g_attr_set[attr] ? g_attr[attr] : bridge_default_attr(attr);
        return 0;
    }
}

void __wrap_SDL_GL_ResetAttributes(void)
{
    memset(g_attr, 0, sizeof(g_attr));
    memset(g_attr_set, 0, sizeof(g_attr_set));
}

SDL_GLContext __wrap_SDL_GL_CreateContext(SDL_Window *window)
{
    int w = 0, h = 0;

    if (window == NULL) {
        SDL_InvalidParamError("window");
        return NULL;
    }
    if (!renderer_vitagl_alive(&w, &h)) {
        SDL_SetError("VitaGL is not initialised");
        platform_log("glbridge: SDL_GL_CreateContext FAIL: VitaGL is not initialised");
        return NULL;
    }
    if (g_context != NULL && g_window != window) {
        SDL_SetError("VitaGL has a single context, already bound to another window");
        return NULL;
    }
    g_context = (SDL_GLContext)&g_context_token;
    g_window = window;
    platform_log("glbridge: SDL_GL_CreateContext -> VitaGL context, drawable %dx%d", w, h);
    return g_context;
}

int __wrap_SDL_GL_MakeCurrent(SDL_Window *window, SDL_GLContext context)
{
    if (context == NULL) {
        return 0; /* releasing: nothing to do with a single context */
    }
    if (context != g_context) {
        return SDL_SetError("Unknown OpenGL context");
    }
    g_window = window;
    return 0;
}

SDL_Window *__wrap_SDL_GL_GetCurrentWindow(void)
{
    return g_context ? g_window : NULL;
}

SDL_GLContext __wrap_SDL_GL_GetCurrentContext(void)
{
    return g_context;
}

void __wrap_SDL_GL_GetDrawableSize(SDL_Window *window, int *w, int *h)
{
    int vw = 0, vh = 0;

    (void)window;
    renderer_vitagl_alive(&vw, &vh);
    if (w) {
        *w = vw;
    }
    if (h) {
        *h = vh;
    }
}

int __wrap_SDL_GL_SetSwapInterval(int interval)
{
    if (interval < 0) {
        /* Adaptive vsync is not available; Ren'Py then retries with the
         * positive value. */
        return SDL_SetError("Adaptive vsync is not supported");
    }
    g_swap_interval = interval;
    vglWaitVblankStart(interval > 0 ? GL_TRUE : GL_FALSE);
    return 0;
}

int __wrap_SDL_GL_GetSwapInterval(void)
{
    return g_swap_interval;
}

/* A system dialog (the on-screen keyboard SDL opens for Ren'Py's text
 * input, via sceImeDialog) is drawn only if the swap tells VitaGL to update
 * common dialogs (TEST_REPORT 7ay); with GL_FALSE the keyboard would never
 * appear and the game would wait for it forever. */
static GLboolean bridge_dialog_active(void)
{
    return sceImeDialogGetStatus() != SCE_COMMON_DIALOG_STATUS_NONE ? GL_TRUE : GL_FALSE;
}

/* Frame timing of the game (TEST_REPORT 7bd): every 10 s, frames presented,
 * the longest interval between two swaps, and texture uploads. */
extern unsigned long unpack_emul_uploads;

/* Time of the last game frame, for the freeze thread dump (stall_diag.c);
 * 0 until the game draws. */
static volatile double g_last_swap_time;

double renpyvita_last_swap_time(void)
{
    return g_last_swap_time;
}

static void bridge_frame_stats(void)
{
    static double window_start, last_swap, max_gap;
    static unsigned frames;
    static unsigned long uploads_at_start;
    double now = platform_time_seconds();

    g_last_swap_time = now;
    if (window_start == 0.0) {
        window_start = last_swap = now;
        uploads_at_start = unpack_emul_uploads;
        return;
    }
    frames++;
    if (now - last_swap > max_gap) {
        max_gap = now - last_swap;
    }
    last_swap = now;
    if (now - window_start >= 10.0) {
        platform_log("glbridge: %u frames in %.1f s (%.1f fps), longest frame %.0f ms, %lu texture uploads", frames,
                     now - window_start, frames / (now - window_start), max_gap * 1000.0,
                     unpack_emul_uploads - uploads_at_start);
        window_start = now;
        frames = 0;
        max_gap = 0.0;
        uploads_at_start = unpack_emul_uploads;
    }
}

void __wrap_SDL_GL_SwapWindow(SDL_Window *window)
{
    (void)window;
    if (g_context != NULL) {
        vglSwapBuffers(bridge_dialog_active());
        bridge_frame_stats();
    }
}

void __wrap_SDL_GL_DeleteContext(SDL_GLContext context)
{
    if (context != NULL && context == g_context) {
        /* VitaGL itself stays alive for the process (it owns the display). */
        g_context = NULL;
        g_window = NULL;
        platform_log("glbridge: SDL_GL_DeleteContext (VitaGL kept alive)");
    }
}
