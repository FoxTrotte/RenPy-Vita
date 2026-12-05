/*
 * VitaGL memory checks for direct render-to-texture (RenPy-Vita, Ren'Py 7
 * native patch 0104, D-068, TEST_REPORT 7cu).
 *
 * The pinned VitaGL sets no GL error when it cannot allocate a texture's
 * memory (gpu_alloc_texture leaves the texture without data and invalid),
 * nor when the depth buffer it adds to a framebuffer at the scene's start
 * cannot be allocated. Rendering into such a texture points the GPU at a
 * colour surface with no memory behind it: the owner's Vita powered itself
 * off ("An error has occurred") in Lake of Voices with video memory nearly
 * exhausted, right after two failed 1920x1080 texture allocations. Patch
 * 0104 asks both questions below and uses the copy path otherwise.
 *
 * On the Vita: vglGetTexDataPointer (vitaGL.h), NULL when the bound texture
 * has no data; vglMemFree for VGL_MEM_VRAM (0) and VGL_MEM_RAM (1), the
 * pools gpu_alloc_mapped_for_gpu draws from. Elsewhere (the host twin's
 * desktop GL reports GL_OUT_OF_MEMORY and never hands out a surface without
 * memory): always 1, and no limit. Not including vitaGL.h keeps these two
 * declarations away from Ren'Py's own GL declarations (uguu).
 *
 * Copied into Ren'Py's module/ (on the include path) by
 * build_renpy7_native.sh.
 */
#ifndef RENPYVITA_GL_STORAGE_H
#define RENPYVITA_GL_STORAGE_H

#ifdef __vita__
#include <stddef.h>

void *vglGetTexDataPointer(unsigned int target);
size_t vglMemFree(int type);

static inline int renpyvita_bound_texture_has_storage(void)
{
    return vglGetTexDataPointer(0x0DE1 /* GL_TEXTURE_2D */) != 0;
}

static inline double renpyvita_gpu_free_bytes(void)
{
    return (double)vglMemFree(0) + (double)vglMemFree(1);
}
#else
static inline int renpyvita_bound_texture_has_storage(void)
{
    return 1;
}

static inline double renpyvita_gpu_free_bytes(void)
{
    return 1e18;
}
#endif

#endif
