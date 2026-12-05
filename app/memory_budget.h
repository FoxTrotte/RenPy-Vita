/*
 * Ren'Py's image cache sized from the GPU memory measured at game start
 * (D-062, TEST_REPORT 7cd), not a fixed 80 MB (D-041).
 *
 * Every texture lives in VitaGL's pools (CDRAM "vram" and uncached RAM). On
 * the device a 1080p game filled both with the 80 MB cache plus text, screens,
 * transitions and movie frames; VitaGL then failed allocations and crashed in
 * gpu_alloc_mipmaps (fixed by VitaGL patch 0002). The budget is what the pools
 * have free when the game starts, minus Ren'Py's 2048x2048 render target
 * (16 MiB, allocated when its display starts) and a reserve for everything
 * that is not in the image cache, clamped to [MIN, MAX] MB.
 */
#ifndef RENPYVITA_MEMORY_BUDGET_H
#define RENPYVITA_MEMORY_BUDGET_H

#include <stddef.h>

#define IMAGE_CACHE_MIN_MB 32
#define IMAGE_CACHE_MAX_MB 80
#define IMAGE_CACHE_RENDER_TARGET_MB 16
#define IMAGE_CACHE_RESERVE_MB 32

int image_cache_budget_mb(size_t vram_free, size_t ram_free);

#endif
