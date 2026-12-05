/*
 * Image cache budget; see memory_budget.h.
 */
#include "app/memory_budget.h"

int image_cache_budget_mb(size_t vram_free, size_t ram_free)
{
    long free_mb = (long)((vram_free + ram_free) / (1024 * 1024));
    long mb = free_mb - IMAGE_CACHE_RENDER_TARGET_MB - IMAGE_CACHE_RESERVE_MB;

    if (mb < IMAGE_CACHE_MIN_MB) {
        mb = IMAGE_CACHE_MIN_MB;
    }
    if (mb > IMAGE_CACHE_MAX_MB) {
        mb = IMAGE_CACHE_MAX_MB;
    }
    return (int)mb;
}
