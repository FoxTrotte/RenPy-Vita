/*
 * Pixel-unpack emulation for the SDL GL bridge (TEST_REPORT 7ap).
 *
 * Pinned VitaGL (e119b3ec) has no GL_PIXEL_UNPACK_BUFFER (glBindBuffer and
 * glBufferData reject the target) and its glTexImage2D ignores
 * GL_UNPACK_ROW_LENGTH. Ren'Py's GLTexture.load_gltexture uploads every
 * surface with exactly that pair (a PBO plus ROW_LENGTH = pitch / 4), so on
 * the pinned VitaGL every texture was created without its pixels.
 *
 * These entry points replace the GL functions Ren'Py fetches through
 * SDL_GL_GetProcAddress. They keep pixel-unpack buffers in RAM, turn a
 * PBO offset into a pointer, and repack rows whenever ROW_LENGTH (or
 * UNPACK_ALIGNMENT) makes the source rows non-tight, so VitaGL only ever sees
 * tightly packed client memory. Every other target and parameter passes
 * through to VitaGL unchanged.
 *
 * Self-contained so tests/host/test_gl_unpack_emul.py can compile it against
 * stub GL functions (define GL_UNPACK_EMUL_HOST_TEST and provide the GL types
 * and constants, stub glTexImage2D & co. and platform_log). Buffer sizes are
 * intptr_t here because VitaGL's GLsizeiptr is unsigned; the ABI matches
 * Ren'Py's signed GLsizeiptr on the 32-bit Vita.
 */
#ifndef RENPYVITA_GL_UNPACK_EMUL_H
#define RENPYVITA_GL_UNPACK_EMUL_H

#ifndef GL_UNPACK_EMUL_HOST_TEST
#include <vitaGL.h>
#endif

#include <stddef.h>
#include <stdint.h>

#ifndef GL_PIXEL_UNPACK_BUFFER
#define GL_PIXEL_UNPACK_BUFFER 0x88EC
#endif
#ifndef GL_PIXEL_UNPACK_BUFFER_BINDING
#define GL_PIXEL_UNPACK_BUFFER_BINDING 0x88EF
#endif

void unpack_emul_glBindBuffer(GLenum target, GLuint buffer);
void unpack_emul_glBufferData(GLenum target, intptr_t size, const void *data, GLenum usage);
void unpack_emul_glBufferSubData(GLenum target, intptr_t offset, intptr_t size, const void *data);
GLboolean unpack_emul_glUnmapBuffer(GLenum target);
void unpack_emul_glDeleteBuffers(GLsizei n, const GLuint *ids);
void unpack_emul_glPixelStorei(GLenum pname, GLint param);
void unpack_emul_glGetIntegerv(GLenum pname, GLint *data);
void unpack_emul_glTexImage2D(GLenum target, GLint level, GLint internalformat, GLsizei width, GLsizei height,
                              GLint border, GLenum format, GLenum type, const void *pixels);
void unpack_emul_glTexSubImage2D(GLenum target, GLint level, GLint xoffset, GLint yoffset, GLsizei width,
                                 GLsizei height, GLenum format, GLenum type, const void *pixels);

/* Large transient buffers (TEST_REPORT 7bl). Every image upload used to
 * malloc and free two or three blocks of width * height * 4 bytes (8-9 MB for
 * a 1080p image): the pixel-unpack copy, the row repack, and the bridge's
 * glCopyTexImage2D readback. Their sizes differ by a little each time, so the
 * newlib heap fragmented until its arena was full (216 of 222 MiB with 76 MiB
 * in use) and an image failed with "Out of memory". Blocks of 256 KiB and
 * more are now rounded up to 1 MiB and kept for reuse, up to
 * BIGBUF_CACHE_MAX bytes in total (two 1080p images; since D-047 these live
 * outside the heap, in their own memory blocks); smaller ones are plain
 * malloc. */
#define BIGBUF_MIN (256u * 1024u)
#define BIGBUF_CACHE_MAX (18u * 1024u * 1024u)
void *bigbuf_get(size_t size);
void bigbuf_put(void *p);
size_t bigbuf_cached_bytes(void);

/* Name -> replacement, or NULL when the name is not emulated. */
void *unpack_emul_override(const char *proc);

#endif
