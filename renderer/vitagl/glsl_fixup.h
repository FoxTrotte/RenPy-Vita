#ifndef RENPYVITA_GLSL_FIXUP_H
#define RENPYVITA_GLSL_FIXUP_H

#include <stddef.h>

/*
 * GLSL source rewrites applied before VitaGL sees a shader (TEST_REPORT 7di).
 *
 * VitaGL translates GLSL to Cg with macros (source/shaders/glsl_translator_hdr.h):
 * "#define s x", "#define t y" and a few pairs, nothing for p and q. Cg only
 * has the .xyzw / .rgba swizzle sets, so a GLSL ".p" or ".q" swizzle (valid
 * GLSL ES 1.00, section 5.5) fails to compile.
 *
 * glsl_fixup_source() rewrites every .stpq swizzle to .xyzw. Returns a
 * malloc'd NUL-terminated copy when something changed (*swizzles = number
 * of swizzles rewritten), NULL when the source is left as it is (nothing to
 * rewrite, a "struct" in the source whose fields could be named s/t/p/q, or
 * out of memory).
 */
char *glsl_fixup_source(const char *src, size_t len, unsigned *swizzles);

#endif
