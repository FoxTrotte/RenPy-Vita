/*
 * Block-cached read-only files for SDL_RWFromFile; see rwops_file.h.
 */
#include "platform/vita/rwops_file.h"

#include <string.h>

void rvf_init(RvfFile *f, rvf_pread_fn pread, void *ctx, int64_t size)
{
    int i;

    memset(f, 0, offsetof(RvfFile, storage));
    f->pread = pread;
    f->ctx = ctx;
    f->size = size < 0 ? 0 : size;
    for (i = 0; i < RVF_BLOCKS; i++) {
        f->block[i].off = -1;
        f->block[i].data = f->storage[i];
    }
}

static RvfBlock *find_block(RvfFile *f, int64_t pos)
{
    int i;

    for (i = 0; i < RVF_BLOCKS; i++) {
        RvfBlock *b = &f->block[i];
        if (b->off >= 0 && pos >= b->off && pos < b->off + (int64_t)b->len) {
            return b;
        }
    }
    return NULL;
}

/* Loads the aligned block holding pos into the least recently used slot. */
static RvfBlock *load_block(RvfFile *f, int64_t pos)
{
    RvfBlock *victim = NULL;
    int64_t off = pos - pos % RVF_BLOCK;
    size_t want = RVF_BLOCK;
    long got;
    int i;

    for (i = 0; i < RVF_BLOCKS; i++) {
        RvfBlock *b = &f->block[i];

        if (b->off < 0) {
            victim = b;
            break;
        }
        if (victim == NULL || b->stamp < victim->stamp) {
            victim = b;
        }
    }
    if (off + (int64_t)want > f->size) {
        want = (size_t)(f->size - off);
    }
    victim->off = -1;
    got = f->pread(f->ctx, victim->data, want, off);
    if (got <= 0) {
        return NULL;
    }
    victim->off = off;
    victim->len = (size_t)got;
    return victim;
}

long rvf_read(RvfFile *f, void *dst, size_t len)
{
    unsigned char *out = (unsigned char *)dst;
    size_t done = 0;

    if (f->pos >= f->size || len == 0) {
        return 0;
    }
    if ((int64_t)len > f->size - f->pos) {
        len = (size_t)(f->size - f->pos);
    }
    while (done < len) {
        size_t left = len - done;
        RvfBlock *b = find_block(f, f->pos);

        if (b != NULL) {
            size_t in_block = (size_t)(b->off + (int64_t)b->len - f->pos);
            size_t n = left < in_block ? left : in_block;

            memcpy(out + done, b->data + (f->pos - b->off), n);
            b->stamp = ++f->clock;
            f->hits++;
            done += n;
            f->pos += (int64_t)n;
            continue;
        }
        if (left >= RVF_BLOCK) {
            /* Large reads bypass the cache: one positional read. */
            long got = f->pread(f->ctx, out + done, left, f->pos);

            f->direct++;
            if (got <= 0) {
                break;
            }
            done += (size_t)got;
            f->pos += got;
            continue;
        }
        f->misses++;
        b = load_block(f, f->pos);
        if (b == NULL) {
            break;
        }
        b->stamp = ++f->clock;
    }
    if (done == 0 && len > 0) {
        return -1;
    }
    return (long)done;
}

int64_t rvf_seek(RvfFile *f, int64_t offset, int whence)
{
    int64_t base = whence == 0 ? 0 : (whence == 1 ? f->pos : f->size);
    int64_t target = base + offset;

    if (target < 0) {
        return -1;
    }
    f->pos = target;
    return target;
}

#ifndef RVF_HOST_TEST
/* ---- SDL / Vita glue --------------------------------------------------------- */

#include <stdlib.h>

#include <SDL2/SDL.h>
#include <psp2/io/fcntl.h>

#include "platform/platform.h"

typedef struct {
    SceUID fd;
    RvfFile file;
} VitaRwFile;

static long vita_pread(void *ctx, void *dst, size_t len, int64_t offset)
{
    VitaRwFile *v = (VitaRwFile *)ctx;
    size_t done = 0;

    /* sceIoPread takes a 32-bit size; Ren'Py's reads are far smaller. */
    while (done < len) {
        size_t chunk = len - done > 0x40000000u ? 0x40000000u : len - done;
        int r = sceIoPread(v->fd, (char *)dst + done, (SceSize)chunk, (SceOff)(offset + (int64_t)done));

        if (r < 0) {
            return done ? (long)done : -1;
        }
        if (r == 0) {
            break;
        }
        done += (size_t)r;
    }
    return (long)done;
}

static Sint64 SDLCALL rw_size(SDL_RWops *rw)
{
    return ((VitaRwFile *)rw->hidden.unknown.data1)->file.size;
}

static Sint64 SDLCALL rw_seek(SDL_RWops *rw, Sint64 offset, int whence)
{
    VitaRwFile *v = (VitaRwFile *)rw->hidden.unknown.data1;
    int w = whence == RW_SEEK_SET ? 0 : (whence == RW_SEEK_CUR ? 1 : 2);
    int64_t r = rvf_seek(&v->file, offset, w);

    if (r < 0) {
        return SDL_SetError("RenPy-Vita file: seek before the start");
    }
    return r;
}

static size_t SDLCALL rw_read(SDL_RWops *rw, void *ptr, size_t size, size_t maxnum)
{
    VitaRwFile *v = (VitaRwFile *)rw->hidden.unknown.data1;
    long got;

    if (size == 0 || maxnum == 0) {
        return 0;
    }
    got = rvf_read(&v->file, ptr, size * maxnum);
    if (got < 0) {
        SDL_SetError("RenPy-Vita file: read error");
        return 0;
    }
    if ((size_t)got % size != 0) {
        /* SDL semantics: whole objects; step back over a partial one. */
        rvf_seek(&v->file, -(int64_t)((size_t)got % size), 1);
    }
    return (size_t)got / size;
}

static size_t SDLCALL rw_write(SDL_RWops *rw, const void *ptr, size_t size, size_t num)
{
    (void)rw;
    (void)ptr;
    (void)size;
    (void)num;
    SDL_SetError("RenPy-Vita file: opened read-only");
    return 0;
}

static int SDLCALL rw_close(SDL_RWops *rw)
{
    if (rw != NULL) {
        VitaRwFile *v = (VitaRwFile *)rw->hidden.unknown.data1;

        if (v != NULL) {
            sceIoClose(v->fd);
            free(v);
        }
        SDL_FreeRW(rw);
    }
    return 0;
}

static int read_only_mode(const char *mode)
{
    return mode != NULL && mode[0] == 'r' && strchr(mode, '+') == NULL;
}

SDL_RWops *__real_SDL_RWFromFile(const char *file, const char *mode);

SDL_RWops *__wrap_SDL_RWFromFile(const char *file, const char *mode)
{
    static int logged;
    VitaRwFile *v;
    SDL_RWops *rw;
    SceOff end;
    SceUID fd;

    if (file == NULL || !read_only_mode(mode)) {
        return __real_SDL_RWFromFile(file, mode);
    }
    fd = sceIoOpen(file, SCE_O_RDONLY, 0);
    if (fd < 0) {
        return __real_SDL_RWFromFile(file, mode); /* SDL reports the error */
    }
    end = sceIoLseek(fd, 0, SCE_SEEK_END);
    v = (VitaRwFile *)malloc(sizeof(*v));
    rw = SDL_AllocRW();
    if (end < 0 || v == NULL || rw == NULL) {
        free(v);
        if (rw != NULL) {
            SDL_FreeRW(rw);
        }
        sceIoClose(fd);
        return __real_SDL_RWFromFile(file, mode);
    }
    v->fd = fd;
    rvf_init(&v->file, vita_pread, v, (int64_t)end);
    rw->size = rw_size;
    rw->seek = rw_seek;
    rw->read = rw_read;
    rw->write = rw_write;
    rw->close = rw_close;
    rw->type = SDL_RWOPS_UNKNOWN;
    rw->hidden.unknown.data1 = v;
    if (!logged) {
        logged = 1;
        platform_log("io: SDL_RWFromFile serves read-only files from %d cached %d KiB blocks (D-053)", RVF_BLOCKS,
                     RVF_BLOCK / 1024);
    }
    return rw;
}
#endif
