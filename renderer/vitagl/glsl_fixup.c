/*
 * GLSL source rewrites applied before VitaGL sees a shader; see glsl_fixup.h.
 * Pure C, no VitaSDK: tests/host/test_glsl_fixup.py compiles it on the host.
 */
#include "renderer/vitagl/glsl_fixup.h"

#include <stdlib.h>
#include <string.h>

static int is_ident_char(char c)
{
    return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '_';
}

static int is_digit(char c)
{
    return c >= '0' && c <= '9';
}

static int is_stpq(char c)
{
    return c == 's' || c == 't' || c == 'p' || c == 'q';
}

/* "struct" as a whole word anywhere in the source. */
static int has_struct(const char *src, size_t len)
{
    size_t i;

    for (i = 0; i + 6 <= len; i++) {
        if (memcmp(src + i, "struct", 6) == 0 && (i == 0 || !is_ident_char(src[i - 1])) &&
            (i + 6 == len || !is_ident_char(src[i + 6]))) {
            return 1;
        }
    }
    return 0;
}

/* Is src[dot] the '.' of a swizzle: preceded by an identifier (not a number
 * such as "1.") or a closing bracket, followed by 1-4 of s/t/p/q and then
 * something that cannot continue an identifier? Returns the swizzle length
 * or 0. */
static size_t stpq_swizzle_at(const char *src, size_t len, size_t dot)
{
    size_t start, n;
    char prev;

    if (dot == 0) {
        return 0;
    }
    prev = src[dot - 1];
    if (prev != ')' && prev != ']') {
        if (!is_ident_char(prev)) {
            return 0;
        }
        start = dot;
        while (start > 0 && is_ident_char(src[start - 1])) {
            start--;
        }
        if (is_digit(src[start])) {
            return 0; /* a number: "1.", "2e5." */
        }
    }
    n = 0;
    while (dot + 1 + n < len && n < 5 && is_stpq(src[dot + 1 + n])) {
        n++;
    }
    if (n == 0 || n > 4) {
        return 0;
    }
    if (dot + 1 + n < len && is_ident_char(src[dot + 1 + n])) {
        return 0; /* a member such as ".size" or ".s2" */
    }
    return n;
}

char *glsl_fixup_source(const char *src, size_t len, unsigned *swizzles)
{
    char *out;
    size_t i, k, n;
    unsigned count = 0;

    if (swizzles != NULL) {
        *swizzles = 0;
    }
    if (src == NULL || has_struct(src, len)) {
        return NULL;
    }
    for (i = 0; i < len; i++) {
        if (src[i] == '.' && stpq_swizzle_at(src, len, i) > 0) {
            count++;
        }
    }
    if (count == 0) {
        return NULL;
    }
    out = (char *)malloc(len + 1);
    if (out == NULL) {
        return NULL;
    }
    memcpy(out, src, len);
    out[len] = '\0';
    for (i = 0; i < len; i++) {
        if (src[i] != '.') {
            continue;
        }
        n = stpq_swizzle_at(src, len, i);
        for (k = 0; k < n; k++) {
            switch (src[i + 1 + k]) {
            case 's': out[i + 1 + k] = 'x'; break;
            case 't': out[i + 1 + k] = 'y'; break;
            case 'p': out[i + 1 + k] = 'z'; break;
            default:  out[i + 1 + k] = 'w'; break;
            }
        }
        i += n;
    }
    if (swizzles != NULL) {
        *swizzles = count;
    }
    return out;
}
