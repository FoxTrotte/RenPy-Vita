/*
 * Read-only files for SDL_RWFromFile with a small block cache (TEST_REPORT
 * 7bs, D-053).
 *
 * Ren'Py reads every file through SDL_RWFromFile: images and sounds (whole
 * files or long sequential runs) and fonts (FreeType: many small reads at
 * scattered offsets, through Python's 8 KB BufferedReader). SDL opens a
 * newlib FILE, whose default 1 KB buffer made sequential reads one
 * sceIoRead per KB (18m); a 64 KB buffer (18n) fixed that but newlib then
 * disables its in-buffer seek optimisation (buffer size != st_blksize), so
 * every seek discarded the buffer and each small font read became a 64 KB
 * card read (19b: 33 MB read to load two 280 KB fonts, 7.6 s).
 *
 * This replaces the FILE with:
 *   - RVF_BLOCKS cached blocks of RVF_BLOCK bytes per file, least recently
 *     used replaced; a small read inside a cached block costs no I/O;
 *   - reads of RVF_BLOCK bytes or more go straight to the file with one
 *     positional read;
 *   - seeks are arithmetic only.
 *
 * The core is portable and takes a pread-like callback, so
 * tests/host/test_rwops_file.py fuzzes it against a real file on the host.
 */
#ifndef RENPYVITA_RWOPS_FILE_H
#define RENPYVITA_RWOPS_FILE_H

#include <stddef.h>
#include <stdint.h>

#define RVF_BLOCK (16 * 1024)
#define RVF_BLOCKS 4

/* Reads up to len bytes at offset; returns bytes read (0 at end) or < 0. */
typedef long (*rvf_pread_fn)(void *ctx, void *dst, size_t len, int64_t offset);

typedef struct {
    int64_t off; /* -1: empty */
    size_t len;
    unsigned stamp;
    unsigned char *data;
} RvfBlock;

typedef struct {
    rvf_pread_fn pread;
    void *ctx;
    int64_t size;
    int64_t pos;
    unsigned clock;
    RvfBlock block[RVF_BLOCKS];
    unsigned char storage[RVF_BLOCKS][RVF_BLOCK];
    /* statistics */
    unsigned long hits, misses, direct;
} RvfFile;

void rvf_init(RvfFile *f, rvf_pread_fn pread, void *ctx, int64_t size);

/* Returns bytes copied to dst (short at end of file), or -1 on a read error
 * with nothing copied. */
long rvf_read(RvfFile *f, void *dst, size_t len);

/* whence: 0 = SET, 1 = CUR, 2 = END. Returns the new position, or -1 (and
 * the position is unchanged) for a negative target. */
int64_t rvf_seek(RvfFile *f, int64_t offset, int whence);

#endif
