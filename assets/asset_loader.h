#ifndef RENPYVITA_ASSET_LOADER_H
#define RENPYVITA_ASSET_LOADER_H

#include <stddef.h>
#include <stdint.h>

/*
 * Read-only asset loading for the renderer spike.
 *
 * The runtime asset provider will eventually own the virtual game filesystem
 * and RPA archive resolution. This module deliberately accepts an app0: path
 * and returns decoded RGBA pixels only.
 */

typedef struct AssetImage {
    uint8_t *pixels;
    int width;
    int height;
    int source_channels;
    size_t decoded_bytes;
    const char *source_path;
} AssetImage;

int asset_load_rgba(const char *path, AssetImage *out);
void asset_free(AssetImage *image);

#endif
