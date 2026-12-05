/*
 * Single translation unit for stb_image.
 *
 * The Vita runtime initially needs PNG and JPEG only. Keeping the decoder set
 * small reduces code size and attack surface; additional formats must be
 * enabled only after a fixture and device test exist.
 */

#define STB_IMAGE_IMPLEMENTATION
#define STBI_ONLY_PNG
#define STBI_ONLY_JPEG
#define STBI_NO_STDIO
#define STBI_NO_HDR
#define STBI_NO_LINEAR
#define STBI_NO_GIF
#define STBI_NO_PIC
#define STBI_NO_PNM

#include "stb_image.h"
