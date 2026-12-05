#include "assets/asset_loader.h"
#include "platform/platform.h"

#include <stdlib.h>
#include <string.h>

#include "stb_image.h"

#define ASSET_MAX_DIMENSION 4096
#define ASSET_MAX_DECODED_BYTES (64u * 1024u * 1024u)

int asset_load_rgba(const char *path, AssetImage *out) {
    memset(out, 0, sizeof(*out));
    out->source_path = path;

    void *file_data = NULL;
    size_t file_size = 0;
    if (platform_read_file(path, &file_data, &file_size) != 0) {
        platform_log("asset: cannot read %s", path);
        return -1;
    }

    int width = 0;
    int height = 0;
    int channels = 0;
    stbi_uc *pixels = stbi_load_from_memory((const stbi_uc *)file_data, (int)file_size,
                                            &width, &height, &channels, 4);
    platform_free_file(file_data);

    if (!pixels) {
        platform_log("asset: decode failed %s: %s", path, stbi_failure_reason());
        return -1;
    }

    if (width <= 0 || height <= 0 || width > ASSET_MAX_DIMENSION || height > ASSET_MAX_DIMENSION) {
        platform_log("asset: rejected dimensions %dx%d for %s", width, height, path);
        stbi_image_free(pixels);
        return -1;
    }

    size_t bytes = (size_t)width * (size_t)height * 4u;
    if (bytes > ASSET_MAX_DECODED_BYTES) {
        platform_log("asset: rejected decoded size %u for %s", (unsigned)bytes, path);
        stbi_image_free(pixels);
        return -1;
    }

    out->pixels = (uint8_t *)pixels;
    out->width = width;
    out->height = height;
    out->source_channels = channels;
    out->decoded_bytes = bytes;

    platform_log("asset: loaded %s: %dx%d, %d source channel(s), %u decoded bytes",
                 path, width, height, channels, (unsigned)bytes);
    return 0;
}

void asset_free(AssetImage *image) {
    if (image && image->pixels) {
        stbi_image_free(image->pixels);
        image->pixels = NULL;
    }
}
