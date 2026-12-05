/*
 * Game icon from a Windows launcher (Game.exe): the largest image of the
 * first RT_GROUP_ICON resource, decoded to RGBA (D-040).
 *
 * The .exe is untrusted input. It is only read, never loaded or run: every
 * offset is bounds-checked, at most 64 MiB of file and 4096 directory
 * entries are considered, and images are limited to 1024x1024. Icon images
 * are PNG (decoded by the app's stb_image) or classic DIBs (1/4/8/24/32 bpp
 * with AND mask, decoded here).
 */
#ifndef RENPYVITA_EXE_ICON_H
#define RENPYVITA_EXE_ICON_H

#include <stddef.h>
#include <stdint.h>

#define EXE_ICON_MAX_DIM 1024

/* On success returns 0 and a malloc'd w*h*4 RGBA (straight alpha) buffer the
 * caller frees with free(); -1 when there is no usable icon. */
int exe_icon_from_file(const char *path, uint8_t **rgba, int *w, int *h);
int exe_icon_from_memory(const uint8_t *data, size_t size, uint8_t **rgba, int *w, int *h);

/* Decodes one icon image (PNG or DIB as stored in RT_ICON); exposed for
 * tests. */
int exe_icon_decode_image(const uint8_t *data, size_t size, uint8_t **rgba, int *w, int *h);

#endif
