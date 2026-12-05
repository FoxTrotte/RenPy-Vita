/*
 * Launch self-check for WebP decoding (TEST_REPORT 7ba, 7bc).
 *
 * Decodes three synthetic images (assets/generated/webp_samples.h: lossy,
 * lossy + alpha plane, lossless) with the linked libwebp (vdpm 1.6.0),
 * compares them with the host's plain-C decode, and checks SDL_image's
 * IMG_Load_RW path that Ren'Py uses. On device (7bc) the vdpm build, a
 * NEON build and a plain-C build all decoded exactly: Methods' WebP failures
 * were the heap running out, not the decoder. Kept because it costs a few
 * milliseconds and tells a decoder fault from a memory fault at once.
 */
#include "app/webp_check.h"

#include <stdlib.h>
#include <string.h>

#include <SDL2/SDL.h>
#include <SDL2/SDL_image.h>
#include <webp/decode.h>

#include "assets/generated/webp_samples.h"
#include "platform/platform.h"

typedef struct {
    const char *name;
    int (*init)(WebPDecoderConfig *, int);
    VP8StatusCode (*decode)(const uint8_t *, size_t, WebPDecoderConfig *);
    void (*free_buffer)(WebPDecBuffer *);
} Decoder;

static const char *status_name(VP8StatusCode s)
{
    static const char *names[] = {"OK", "OUT_OF_MEMORY", "INVALID_PARAM", "BITSTREAM_ERROR",
                                  "UNSUPPORTED_FEATURE", "SUSPENDED", "USER_ABORT", "NOT_ENOUGH_DATA"};
    return (unsigned)s < sizeof(names) / sizeof(names[0]) ? names[s] : "?";
}

/* "OK exact", "OK maxdiff N", or the libwebp status. */
static void check_one(const Decoder *d, const unsigned char *data, size_t size, const unsigned char *expect,
                      char *out, size_t cap, int *ok)
{
    WebPDecoderConfig config;
    VP8StatusCode st;
    int maxdiff = 0;
    size_t i, n = (size_t)WEBP_SAMPLE_W * WEBP_SAMPLE_H * 4;

    if (!d->init(&config, WEBP_DECODER_ABI_VERSION)) {
        snprintf(out, cap, "init failed");
        *ok = 0;
        return;
    }
    config.output.colorspace = MODE_RGBA;
    st = d->decode(data, size, &config);
    if (st != VP8_STATUS_OK) {
        snprintf(out, cap, "%s", status_name(st));
        *ok = 0;
        return;
    }
    if (config.output.width != WEBP_SAMPLE_W || config.output.height != WEBP_SAMPLE_H) {
        snprintf(out, cap, "size %dx%d", config.output.width, config.output.height);
        *ok = 0;
    } else {
        const uint8_t *px = config.output.u.RGBA.rgba;
        int stride = config.output.u.RGBA.stride;
        int x, y;

        for (y = 0; y < WEBP_SAMPLE_H; y++) {
            for (x = 0; x < WEBP_SAMPLE_W * 4; x++) {
                int a = px[y * stride + x], b = expect[(size_t)y * WEBP_SAMPLE_W * 4 + (size_t)x];
                int dd = a > b ? a - b : b - a;
                if (dd > maxdiff) {
                    maxdiff = dd;
                }
            }
        }
        (void)n;
        (void)i;
        if (maxdiff == 0) {
            snprintf(out, cap, "OK exact");
        } else {
            snprintf(out, cap, "OK maxdiff %d", maxdiff);
            if (maxdiff > 8) {
                *ok = 0;
            }
        }
    }
    d->free_buffer(&config.output);
}

/* The path Ren'Py takes: SDL_image's IMG_Load_RW on a WebP stream. */
static void check_sdl_image(char *out, size_t cap)
{
    static const struct {
        const char *name;
        const unsigned char *data;
        size_t size;
    } s[] = {
        {"lossy", webp_sample_lossy, sizeof(webp_sample_lossy)},
        {"alpha", webp_sample_alpha, sizeof(webp_sample_alpha)},
        {"lossless", webp_sample_lossless, sizeof(webp_sample_lossless)},
    };
    size_t i, used = 0;

    out[0] = '\0';
    for (i = 0; i < sizeof(s) / sizeof(s[0]); i++) {
        SDL_Surface *surf = IMG_Load_RW(SDL_RWFromConstMem(s[i].data, (int)s[i].size), 1);
        int n = snprintf(out + used, cap - used, "%s%s %s", i ? " | " : "", s[i].name,
                         surf != NULL ? "OK" : IMG_GetError());
        if (n > 0 && (size_t)n < cap - used) {
            used += (size_t)n;
        }
        if (surf != NULL) {
            SDL_FreeSurface(surf);
        }
    }
}

void webp_check_log(void)
{
    static const Decoder decoders[] = {
        {"libwebp (vdpm 1.6.0)", WebPInitDecoderConfigInternal, WebPDecode, WebPFreeDecBuffer},
    };
    size_t i;
    char sdl[256];

    for (i = 0; i < sizeof(decoders) / sizeof(decoders[0]); i++) {
        char a[48], b[48], c[48];
        int ok = 1;

        check_one(&decoders[i], webp_sample_lossy, sizeof(webp_sample_lossy), webp_expect_lossy, a, sizeof(a), &ok);
        check_one(&decoders[i], webp_sample_alpha, sizeof(webp_sample_alpha), webp_expect_alpha, b, sizeof(b), &ok);
        check_one(&decoders[i], webp_sample_lossless, sizeof(webp_sample_lossless), webp_expect_lossless, c,
                  sizeof(c), &ok);
        platform_log("webp: %-20s lossy %s | alpha %s | lossless %s -> %s", decoders[i].name, a, b, c,
                     ok ? "PASS" : "FAIL");
    }
    check_sdl_image(sdl, sizeof(sdl));
    platform_log("webp: SDL_image IMG_Load_RW: %s", sdl);
}

/*
 * SDL_image's IMG_LoadWEBP_RW reports only "Failed to decode WEBP". These
 * wrappers (linked with --wrap for the SDL_image object) log libwebp's own
 * status for the first failures, so a game's failing image says why.
 */
uint8_t *__real_WebPDecodeRGBAInto(const uint8_t *data, size_t size, uint8_t *out, size_t out_size, int stride);
uint8_t *__real_WebPDecodeRGBInto(const uint8_t *data, size_t size, uint8_t *out, size_t out_size, int stride);

static void log_failure(const char *what, const uint8_t *data, size_t size)
{
    static int logged;
    WebPDecoderConfig config;
    VP8StatusCode st = VP8_STATUS_INVALID_PARAM;

    if (logged >= 5) {
        return;
    }
    logged++;
    if (WebPInitDecoderConfig(&config)) {
        st = WebPDecode(data, size, &config);
        WebPFreeDecBuffer(&config.output);
    }
    platform_log("webp: %s failed: libwebp status %s (%u bytes)%s", what, status_name(st), (unsigned)size,
                 logged == 5 ? "; further failures not logged" : "");
}

uint8_t *__wrap_WebPDecodeRGBAInto(const uint8_t *data, size_t size, uint8_t *out, size_t out_size, int stride)
{
    uint8_t *r = __real_WebPDecodeRGBAInto(data, size, out, out_size, stride);

    if (r == NULL) {
        log_failure("WebPDecodeRGBAInto", data, size);
    }
    return r;
}

uint8_t *__wrap_WebPDecodeRGBInto(const uint8_t *data, size_t size, uint8_t *out, size_t out_size, int stride)
{
    uint8_t *r = __real_WebPDecodeRGBInto(data, size, out, out_size, stride);

    if (r == NULL) {
        log_failure("WebPDecodeRGBInto", data, size);
    }
    return r;
}
