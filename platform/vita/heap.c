/*
 * newlib heap sized from the memory actually free at start-up (D-042,
 * TEST_REPORT 7bc).
 *
 * VitaSDK's newlib (libc.a, lib_a-sbrk.o) reserves one fixed USER_RW memory
 * block for malloc at start-up: 128 MiB unless the program defines
 * _newlib_heap_size_user. Python, Ren'Py and every decoded image share that
 * heap, and a 1920x1080 game ran out of it ("Failed to allocate SDL_Surface",
 * libwebp failing mid-decode) while ~80 MiB of user RAM stayed unused.
 *
 * This file replaces that object: it defines every global symbol
 * lib_a-sbrk.o defines (_init_vita_heap, _free_vita_heap, _sbrk_r,
 * _get_vita_heap_size), so the linker does not pull it from libc.a; a
 * duplicate-symbol link error would say otherwise. Behaviour is the same
 * except for the size: all free user RAM minus a reserve for what is not
 * malloc'd (VitaGL's own pools, thread stacks, system modules), never less
 * than the SDK default if that fits, shrinking in 8 MiB steps if the
 * allocation fails. Called by the CRT before main() and before any
 * constructor, so it must not use anything that allocates.
 */
#include <errno.h>
#include <malloc.h>
#include <reent.h>
#include <stddef.h>

#include <psp2/io/fcntl.h>
#include <psp2/io/stat.h>
#include <psp2/kernel/sysmem.h>
#include <psp2/kernel/threadmgr.h>

#define MIB (1024u * 1024u)
/* Left outside the heap: VitaGL's pools (its RAM texture pool is sized from
 * what is left, renderer_vitagl.c, D-044), thread stacks (CPython threads
 * are 1 MiB each), SDL/audio threads, IME and common-dialog modules, the
 * shader compiler module. The heap peaked at 142 MiB in a real game (7bf). */
/* D-044: VitaGL's RAM texture pool (renderer_vitagl.c leaves 88 MiB of what
 * is free at its init) and, since D-047, the large allocations below. */
#define HEAP_RESERVE (160u * MIB)
/* Big-heap mode (TEST_REPORT 7cy): renpy7.bin starting a game whose scripts
 * do not fit (script paging on, the game's cache holds the marker below).
 * Ren'Py 7 games load images at half size without mipmaps, so VitaGL's RAM
 * pool needs little beyond its own ~36 MiB, and 83 MiB of user RAM stayed
 * free during play: the reserve drops to 96 MiB (renderer_vitagl.c gives
 * VitaGL's RAM pool what is free minus 48 MiB instead of minus 88). */
/* 80 since device run H (TEST_REPORT 7cz): with 96, 39-43 MiB of user RAM
 * stayed free while the 237 MiB heap ran out. */
#define HEAP_RESERVE_BIG (80u * MIB)
/* Big-heap mode for Ren'Py 8 games in eboot.bin (TEST_REPORT 7dl): the
 * picker restarts eboot.bin with HANDOFF_EBOOT_GAME for a game whose cache
 * holds the marker. Summertime Saga 21.0 kept 157 MiB in use in a 170 MiB
 * heap while 67-75 MiB of user RAM stayed free; VitaGL's RAM pool used up to
 * 63 of its 68 MiB and large blocks peaked at 35 MiB, so the reserve drops
 * by 40 MiB and renderer_vitagl.c gives the pool what is free minus 48 MiB
 * (as much as before) instead of minus 88. */
#define HEAP_RESERVE_BIG8 (120u * MIB)
#define BIG_HEAP_REQUEST "ux0:data/RenPy-Vita/handoff-to-renpy7.txt"
#define BIG_HEAP_REQUEST_EBOOT "ux0:data/RenPy-Vita/handoff-eboot-game.txt" /* HANDOFF_EBOOT_GAME */
#define BIG_HEAP_MARKER "/game/cache/renpyvita-bigheap.txt"
#define HEAP_SDK_DEFAULT (128u * MIB)
#define HEAP_MIN (32u * MIB)
#define HEAP_STEP (8u * MIB)

static SceKernelLwMutexWork g_sbrk_mutex;
static SceUID g_heap_block = -1;
static char *g_heap_base;
static char *g_heap_cur;
static char *g_heap_end;
static unsigned int g_heap_size;

/* Read by platform_vita.c for the start-up log. */
unsigned int renpyvita_heap_free_at_start;

/* 1 in renpy7.bin's big-heap mode, 2 in eboot.bin's (Ren'Py 8, 7dl); read by
 * renderer_vitagl.c, renpy7_main.c and the launchers' heap_info(). */
int renpyvita_big_heap;

/* Whether the game in renpy7.bin's pending request ("game <base>\n...")
 * has the big-heap marker. Runs before anything can allocate: kernel calls
 * and stack buffers only. Only renpy7.bin finds a request here: eboot.bin
 * starts after renpy7.bin has taken (deleted) it. */
static int wants_big_heap(const char *request)
{
    char buf[600];
    char path[700];
    SceIoStat st;
    int n, i, len;
    SceUID fd = sceIoOpen(request, SCE_O_RDONLY, 0);

    if (fd < 0) {
        return 0;
    }
    n = sceIoRead(fd, buf, sizeof(buf) - 1);
    sceIoClose(fd);
    if (n <= 5 || buf[0] != 'g' || buf[1] != 'a' || buf[2] != 'm' || buf[3] != 'e' || buf[4] != ' ') {
        return 0;
    }
    buf[n] = '\0';
    for (len = 0; 5 + len < n && buf[5 + len] != '\n' && buf[5 + len] != '\r'; len++) {
    }
    if (len == 0 || len + (int)sizeof(BIG_HEAP_MARKER) >= (int)sizeof(path)) {
        return 0;
    }
    for (i = 0; i < len; i++) {
        path[i] = buf[5 + i];
    }
    for (i = 0; BIG_HEAP_MARKER[i] != '\0'; i++) {
        path[len + i] = BIG_HEAP_MARKER[i];
    }
    path[len + i] = '\0';
    return sceIoGetstat(path, &st) >= 0;
}

void _init_vita_heap(void)
{
    SceKernelFreeMemorySizeInfo info;
    unsigned int size = HEAP_SDK_DEFAULT;

    g_heap_base = g_heap_cur = g_heap_end = NULL;
    g_heap_size = 0;
    if (sceKernelCreateLwMutex(&g_sbrk_mutex, "sbrk mutex", 0, 0, NULL) < 0) {
        return;
    }
    info.size = sizeof(info);
    if (sceKernelGetFreeMemorySize(&info) == 0 && info.size_user > 0) {
        unsigned int free_user = (unsigned int)info.size_user;

        unsigned int reserve = HEAP_RESERVE;

        renpyvita_heap_free_at_start = free_user;
        if (wants_big_heap(BIG_HEAP_REQUEST)) {
            renpyvita_big_heap = 1;
            reserve = HEAP_RESERVE_BIG;
        } else if (wants_big_heap(BIG_HEAP_REQUEST_EBOOT)) {
            renpyvita_big_heap = 2;
            reserve = HEAP_RESERVE_BIG8;
        }
        size = free_user > reserve + HEAP_MIN ? free_user - reserve : HEAP_MIN;
        size &= ~(MIB - 1u);
    }
    for (; size >= HEAP_MIN; size -= HEAP_STEP) {
        void *base = NULL;
        SceUID block = sceKernelAllocMemBlock("Newlib heap", SCE_KERNEL_MEMBLOCK_TYPE_USER_RW, size, NULL);

        if (block < 0) {
            continue;
        }
        if (sceKernelGetMemBlockBase(block, &base) < 0) {
            sceKernelFreeMemBlock(block);
            continue;
        }
        g_heap_block = block;
        g_heap_base = g_heap_cur = (char *)base;
        g_heap_end = g_heap_base + size;
        g_heap_size = size;
        return;
    }
}

void _free_vita_heap(void)
{
    sceKernelDeleteLwMutex(&g_sbrk_mutex);
    if (g_heap_block >= 0) {
        sceKernelFreeMemBlock(g_heap_block);
    }
    g_heap_block = -1;
    g_heap_base = g_heap_cur = g_heap_end = NULL;
}

unsigned int _get_vita_heap_size(void)
{
    return g_heap_size;
}

void *_sbrk_r(struct _reent *reent, ptrdiff_t incr)
{
    char *prev;

    if (sceKernelLockLwMutex(&g_sbrk_mutex, 1, NULL) < 0) {
        reent->_errno = ENOMEM;
        return (void *)-1;
    }
    if (g_heap_base == NULL || g_heap_cur + incr >= g_heap_end || g_heap_cur + incr < g_heap_base) {
        sceKernelUnlockLwMutex(&g_sbrk_mutex, 1);
        reent->_errno = ENOMEM;
        return (void *)-1;
    }
    prev = g_heap_cur;
    g_heap_cur += incr;
    sceKernelUnlockLwMutex(&g_sbrk_mutex, 1);
    return prev;
}

/* ---- Large allocations outside the heap (D-047, TEST_REPORT 7bm) -----------
 *
 * newlib's malloc has no mmap: every block, however large, is carved from
 * this one sbrk arena and a freed hole can only be reused by a request that
 * fits in it. A real game decodes images of 2-9 MB in slightly different
 * sizes all the time (surfaces, WebP buffers, upload copies); in device runs
 * 18m and 18n the arena reached 205-216 of 222 MiB with 76-108 MiB in use,
 * and images then failed with "Out of memory" / libwebp OUT_OF_MEMORY.
 *
 * Linked with --wrap=malloc,free,calloc,realloc,memalign (CMakeLists.txt):
 * requests of LARGE_MIN bytes or more get their own USER_RW memory block,
 * returned to the kernel on free, so they cannot fragment the heap; if no
 * block is available they fall back to the heap. Everything else, and every
 * memalign, goes to newlib unchanged. VitaGL is built with
 * HAVE_WRAPPED_ALLOCATORS, so its GPU-mapped fallback memory comes from
 * __real_* and stays inside the heap that it maps for the GPU.
 *
 * A pointer is ours when it lies outside the heap; the header in front of it
 * carries a magic word, the block UID and the size. Pointers that newlib's
 * internal _malloc_r/_free_r handle (stdio buffers, strdup) are heap pointers
 * and never reach the large path.
 */
#include <stdint.h>
#include <string.h>

#define LARGE_MIN (2u * MIB)
#define LARGE_ROUND (64u * 1024u)
#define LARGE_HEADER 64u
#define LARGE_MAGIC 0x4C524731u /* "LRG1" */

typedef struct {
    uint32_t magic;
    SceUID block;
    size_t size;     /* requested */
    size_t capacity; /* usable bytes after the header */
} LargeHeader;

void *__real_malloc(size_t size);
void __real_free(void *ptr);
void *__real_calloc(size_t n, size_t size);
void *__real_realloc(void *ptr, size_t size);
void *__real_memalign(size_t alignment, size_t size);

/* Statistics for the mem: log line (racy reads are fine). */
volatile unsigned renpyvita_large_live, renpyvita_large_fallbacks;
volatile size_t renpyvita_large_bytes, renpyvita_large_peak;

static int in_heap(const void *p)
{
    return g_heap_base != NULL && (const char *)p >= g_heap_base && (const char *)p < g_heap_end;
}

static LargeHeader *large_header(void *p)
{
    LargeHeader *h;

    if (p == NULL || in_heap(p) || ((uintptr_t)p & (LARGE_HEADER - 1u)) != 0) {
        return NULL;
    }
    h = (LargeHeader *)((char *)p - LARGE_HEADER);
    return h->magic == LARGE_MAGIC ? h : NULL;
}

static void *large_alloc(size_t size)
{
    size_t total = (size + LARGE_HEADER + LARGE_ROUND - 1u) & ~(size_t)(LARGE_ROUND - 1u);
    SceUID block;
    void *base = NULL;
    LargeHeader *h;
    size_t now;

    if (size > 512u * MIB) {
        return NULL;
    }
    block = sceKernelAllocMemBlock("renpyvita large", SCE_KERNEL_MEMBLOCK_TYPE_USER_RW, total, NULL);
    if (block < 0) {
        __sync_fetch_and_add(&renpyvita_large_fallbacks, 1u);
        return NULL;
    }
    if (sceKernelGetMemBlockBase(block, &base) < 0 || base == NULL) {
        sceKernelFreeMemBlock(block);
        __sync_fetch_and_add(&renpyvita_large_fallbacks, 1u);
        return NULL;
    }
    h = (LargeHeader *)base;
    h->magic = LARGE_MAGIC;
    h->block = block;
    h->size = size;
    h->capacity = total - LARGE_HEADER;
    __sync_fetch_and_add(&renpyvita_large_live, 1u);
    now = __sync_add_and_fetch(&renpyvita_large_bytes, total);
    if (now > renpyvita_large_peak) {
        renpyvita_large_peak = now;
    }
    return (char *)base + LARGE_HEADER;
}

static void large_free(LargeHeader *h)
{
    SceUID block = h->block;
    size_t total = h->capacity + LARGE_HEADER;

    h->magic = 0;
    __sync_fetch_and_sub(&renpyvita_large_live, 1u);
    __sync_fetch_and_sub(&renpyvita_large_bytes, total);
    sceKernelFreeMemBlock(block);
}

void *__wrap_malloc(size_t size)
{
    if (size >= LARGE_MIN) {
        void *p = large_alloc(size);
        if (p != NULL) {
            return p;
        }
    }
    return __real_malloc(size);
}

void *__wrap_calloc(size_t n, size_t size)
{
    if (size != 0 && n > SIZE_MAX / size) {
        return NULL;
    }
    if (n * size >= LARGE_MIN) {
        void *p = large_alloc(n * size);
        if (p != NULL) {
            memset(p, 0, n * size);
            return p;
        }
    }
    return __real_calloc(n, size);
}

void __wrap_free(void *ptr)
{
    LargeHeader *h = large_header(ptr);

    if (h != NULL) {
        large_free(h);
        return;
    }
    __real_free(ptr);
}

void *__wrap_realloc(void *ptr, size_t size)
{
    LargeHeader *h = large_header(ptr);
    void *p;

    if (ptr == NULL) {
        return __wrap_malloc(size);
    }
    if (h == NULL) {
        if (size >= LARGE_MIN) {
            /* A heap block growing past the threshold moves out. */
            p = large_alloc(size);
            if (p != NULL) {
                size_t old = malloc_usable_size(ptr);
                memcpy(p, ptr, old < size ? old : size);
                __real_free(ptr);
                return p;
            }
        }
        return __real_realloc(ptr, size);
    }
    if (size == 0) {
        large_free(h);
        return NULL;
    }
    if (size <= h->capacity && size >= LARGE_MIN) {
        h->size = size;
        return ptr;
    }
    p = size >= LARGE_MIN ? large_alloc(size) : NULL;
    if (p == NULL) {
        p = __real_malloc(size);
    }
    if (p == NULL) {
        return NULL;
    }
    memcpy(p, ptr, h->size < size ? h->size : size);
    large_free(h);
    return p;
}

/* memalign stays in the heap (VitaGL maps the heap for the GPU and tells its
 * memory apart by address); wrapped only because HAVE_WRAPPED_ALLOCATORS
 * VitaGL refers to __real_memalign. */
void *__wrap_memalign(size_t alignment, size_t size)
{
    return __real_memalign(alignment, size);
}
