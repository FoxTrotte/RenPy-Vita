/*
 * Windows PE icon extraction; see exe_icon.h. Formats: Microsoft PE/COFF
 * specification (resource directory, section table) and the ICO/GRPICONDIR
 * layout documented with LoadIcon/CreateIconFromResourceEx.
 */
#include "app/exe_icon.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "stb_image.h"

#define EXE_MAX_FILE (64u * 1024u * 1024u)
#define EXE_MAX_SECTIONS 96
#define EXE_MAX_DIR_ENTRIES 4096
#define EXE_MAX_ICON_BYTES (4u * 1024u * 1024u)
#define RT_ICON 3
#define RT_GROUP_ICON 14

typedef struct {
    const uint8_t *d;
    size_t n;
} Buf;

static int rd16(const Buf *b, size_t off, uint32_t *v)
{
    if (off > b->n || b->n - off < 2) {
        return -1;
    }
    *v = (uint32_t)b->d[off] | ((uint32_t)b->d[off + 1] << 8);
    return 0;
}

static int rd32(const Buf *b, size_t off, uint32_t *v)
{
    if (off > b->n || b->n - off < 4) {
        return -1;
    }
    *v = (uint32_t)b->d[off] | ((uint32_t)b->d[off + 1] << 8) | ((uint32_t)b->d[off + 2] << 16) |
         ((uint32_t)b->d[off + 3] << 24);
    return 0;
}

typedef struct {
    uint32_t va, vsize, raw_off, raw_size;
} Section;

typedef struct {
    Buf file;
    Section sec[EXE_MAX_SECTIONS];
    int nsec;
    size_t rsrc_off;  /* file offset of the resource section start */
    size_t rsrc_size; /* bytes available from rsrc_off */
} Pe;

/* File offset of [rva, rva+len) if it lies inside one section's raw data. */
static int rva_to_off(const Pe *pe, uint32_t rva, uint32_t len, size_t *off)
{
    int i;

    for (i = 0; i < pe->nsec; i++) {
        const Section *s = &pe->sec[i];
        uint32_t delta;

        if (rva < s->va) {
            continue;
        }
        delta = rva - s->va;
        if (delta >= s->raw_size || s->raw_size - delta < len) {
            continue;
        }
        if ((size_t)s->raw_off + delta > pe->file.n || pe->file.n - ((size_t)s->raw_off + delta) < len) {
            return -1;
        }
        *off = (size_t)s->raw_off + delta;
        return 0;
    }
    return -1;
}

static int pe_open(Pe *pe, const uint8_t *data, size_t size)
{
    uint32_t lfanew, sig, nsec, optsize, magic, ndirs, rsrc_rva, rsrc_len;
    size_t opt, dirs, sect;
    int i;

    memset(pe, 0, sizeof(*pe));
    pe->file.d = data;
    pe->file.n = size;
    if (size < 64 || data[0] != 'M' || data[1] != 'Z' || rd32(&pe->file, 0x3C, &lfanew) != 0) {
        return -1;
    }
    if (rd32(&pe->file, lfanew, &sig) != 0 || sig != 0x00004550u /* "PE\0\0" */) {
        return -1;
    }
    if (rd16(&pe->file, (size_t)lfanew + 6, &nsec) != 0 || rd16(&pe->file, (size_t)lfanew + 20, &optsize) != 0) {
        return -1;
    }
    opt = (size_t)lfanew + 24;
    if (rd16(&pe->file, opt, &magic) != 0) {
        return -1;
    }
    if (magic == 0x10B) { /* PE32 */
        if (rd32(&pe->file, opt + 92, &ndirs) != 0) {
            return -1;
        }
        dirs = opt + 96;
    } else if (magic == 0x20B) { /* PE32+ */
        if (rd32(&pe->file, opt + 108, &ndirs) != 0) {
            return -1;
        }
        dirs = opt + 112;
    } else {
        return -1;
    }
    if (ndirs <= 2 || dirs + 3 * 8 > opt + optsize) {
        return -1; /* no resource directory entry */
    }
    if (rd32(&pe->file, dirs + 2 * 8, &rsrc_rva) != 0 || rd32(&pe->file, dirs + 2 * 8 + 4, &rsrc_len) != 0 ||
        rsrc_rva == 0 || rsrc_len < 16) {
        return -1;
    }
    if (nsec == 0 || nsec > EXE_MAX_SECTIONS) {
        return -1;
    }
    sect = opt + optsize;
    for (i = 0; i < (int)nsec; i++) {
        size_t s = sect + (size_t)i * 40;
        Section *x = &pe->sec[i];

        if (rd32(&pe->file, s + 8, &x->vsize) != 0 || rd32(&pe->file, s + 12, &x->va) != 0 ||
            rd32(&pe->file, s + 16, &x->raw_size) != 0 || rd32(&pe->file, s + 20, &x->raw_off) != 0) {
            return -1;
        }
        if (x->vsize != 0 && x->vsize < x->raw_size) {
            x->raw_size = x->vsize; /* the tail of raw data past vsize is padding */
        }
    }
    pe->nsec = (int)nsec;
    if (rva_to_off(pe, rsrc_rva, 16, &pe->rsrc_off) != 0) {
        return -1;
    }
    /* Resource offsets are relative to rsrc_off; allow up to the end of the
     * containing section's raw data. */
    for (i = 0; i < pe->nsec; i++) {
        const Section *x = &pe->sec[i];
        if (rsrc_rva >= x->va && rsrc_rva - x->va < x->raw_size) {
            pe->rsrc_size = x->raw_size - (rsrc_rva - x->va);
            if (pe->rsrc_size > pe->file.n - pe->rsrc_off) {
                pe->rsrc_size = pe->file.n - pe->rsrc_off;
            }
        }
    }
    return 0;
}

static int rsrc32(const Pe *pe, uint32_t rel, uint32_t *v)
{
    Buf b;

    b.d = pe->file.d + pe->rsrc_off;
    b.n = pe->rsrc_size;
    return rd32(&b, rel, v);
}

static int rsrc16(const Pe *pe, uint32_t rel, uint32_t *v)
{
    Buf b;

    b.d = pe->file.d + pe->rsrc_off;
    b.n = pe->rsrc_size;
    return rd16(&b, rel, v);
}

/*
 * In the directory at rel (relative to the resource section), finds the
 * entry with integer id (or the first entry when id < 0). Returns its
 * OffsetToData (high bit = subdirectory) or -1.
 */
static int64_t dir_find(const Pe *pe, uint32_t rel, int64_t id)
{
    uint32_t named, ids, i, total;

    if (rsrc16(pe, rel + 12, &named) != 0 || rsrc16(pe, rel + 14, &ids) != 0) {
        return -1;
    }
    total = named + ids;
    if (total > EXE_MAX_DIR_ENTRIES) {
        total = EXE_MAX_DIR_ENTRIES;
    }
    for (i = 0; i < total; i++) {
        uint32_t name, data;

        if (rsrc32(pe, rel + 16 + i * 8, &name) != 0 || rsrc32(pe, rel + 16 + i * 8 + 4, &data) != 0) {
            return -1;
        }
        if (id < 0 || (!(name & 0x80000000u) && (int64_t)name == id)) {
            return (int64_t)data;
        }
    }
    return -1;
}

/* type -> name/id -> first language -> data entry: file offset and size. */
static int find_resource(const Pe *pe, uint32_t type, int64_t id, size_t *off, uint32_t *size)
{
    int64_t e;
    uint32_t rva;

    e = dir_find(pe, 0, type);
    if (e < 0 || !(e & 0x80000000)) {
        return -1;
    }
    e = dir_find(pe, (uint32_t)(e & 0x7FFFFFFF), id);
    if (e < 0 || !(e & 0x80000000)) {
        return -1;
    }
    e = dir_find(pe, (uint32_t)(e & 0x7FFFFFFF), -1);
    if (e < 0 || (e & 0x80000000)) {
        return -1;
    }
    if (rsrc32(pe, (uint32_t)e, &rva) != 0 || rsrc32(pe, (uint32_t)e + 4, size) != 0) {
        return -1;
    }
    if (*size == 0 || *size > EXE_MAX_ICON_BYTES) {
        return -1;
    }
    return rva_to_off(pe, rva, *size, off);
}

/* ---- icon image decoding ------------------------------------------------ */

static int decode_png(const uint8_t *data, size_t size, uint8_t **rgba, int *w, int *h)
{
    int iw, ih, comp;
    stbi_uc *px;

    if (size > (size_t)0x7FFFFFFF || !stbi_info_from_memory(data, (int)size, &iw, &ih, &comp) || iw <= 0 ||
        ih <= 0 || iw > EXE_ICON_MAX_DIM || ih > EXE_ICON_MAX_DIM) {
        return -1;
    }
    px = stbi_load_from_memory(data, (int)size, &iw, &ih, &comp, 4);
    if (px == NULL) {
        return -1;
    }
    *rgba = (uint8_t *)malloc((size_t)iw * (size_t)ih * 4);
    if (*rgba == NULL) {
        stbi_image_free(px);
        return -1;
    }
    memcpy(*rgba, px, (size_t)iw * (size_t)ih * 4);
    stbi_image_free(px);
    *w = iw;
    *h = ih;
    return 0;
}

static int decode_dib(const uint8_t *data, size_t size, uint8_t **rgba, int *w, int *h)
{
    Buf b = {data, size};
    uint32_t hdr, uw, uh, bpp, comp, used;
    int32_t width, height;
    size_t pal_off, pal_count = 0, xor_off, xor_stride, and_off, and_stride;
    int has_and, any_alpha = 0, x, y;
    uint8_t *out;

    if (rd32(&b, 0, &hdr) != 0 || hdr < 40 || hdr > size || rd32(&b, 4, &uw) != 0 || rd32(&b, 8, &uh) != 0 ||
        rd16(&b, 14, &bpp) != 0 || rd32(&b, 16, &comp) != 0 || rd32(&b, 32, &used) != 0) {
        return -1;
    }
    width = (int32_t)uw;
    height = (int32_t)uh / 2; /* XOR image + AND mask */
    if (width <= 0 || height <= 0 || width > 256 || height > 256) {
        return -1;
    }
    if (comp != 0 && !(comp == 3 && bpp == 32)) {
        return -1;
    }
    if (bpp != 1 && bpp != 4 && bpp != 8 && bpp != 24 && bpp != 32) {
        return -1;
    }
    pal_off = hdr;
    if (bpp <= 8) {
        pal_count = used ? used : (1u << bpp);
        if (pal_count > 256) {
            return -1;
        }
    }
    xor_off = pal_off + pal_count * 4 + (comp == 3 && hdr == 40 ? 12 : 0);
    xor_stride = (((size_t)width * bpp + 31) / 32) * 4;
    and_stride = (((size_t)width + 31) / 32) * 4;
    and_off = xor_off + xor_stride * (size_t)height;
    if (and_off > size) {
        return -1;
    }
    has_and = size - and_off >= and_stride * (size_t)height;
    if (!has_and && bpp != 32) {
        return -1;
    }
    out = (uint8_t *)malloc((size_t)width * (size_t)height * 4);
    if (out == NULL) {
        return -1;
    }
    for (y = 0; y < height; y++) {
        const uint8_t *row = data + xor_off + xor_stride * (size_t)(height - 1 - y);
        const uint8_t *mrow = has_and ? data + and_off + and_stride * (size_t)(height - 1 - y) : NULL;

        for (x = 0; x < width; x++) {
            uint8_t *o = out + ((size_t)y * (size_t)width + (size_t)x) * 4;
            uint32_t idx = 0;
            const uint8_t *pal;

            switch (bpp) {
            case 32:
                o[0] = row[x * 4 + 2];
                o[1] = row[x * 4 + 1];
                o[2] = row[x * 4 + 0];
                o[3] = row[x * 4 + 3];
                any_alpha |= o[3] != 0;
                continue;
            case 24:
                o[0] = row[x * 3 + 2];
                o[1] = row[x * 3 + 1];
                o[2] = row[x * 3 + 0];
                o[3] = 255;
                break;
            case 8:
                idx = row[x];
                break;
            case 4:
                idx = (row[x / 2] >> ((x & 1) ? 0 : 4)) & 0x0F;
                break;
            default:
                idx = (row[x / 8] >> (7 - (x & 7))) & 1;
                break;
            }
            if (bpp <= 8) {
                if (idx >= pal_count) {
                    idx = 0;
                }
                pal = data + pal_off + idx * 4;
                o[0] = pal[2];
                o[1] = pal[1];
                o[2] = pal[0];
                o[3] = 255;
            }
            if (mrow != NULL && ((mrow[x / 8] >> (7 - (x & 7))) & 1)) {
                o[3] = 0;
            }
        }
        /* 32 bpp without any alpha: the AND mask is the only transparency. */
    }
    if (bpp == 32 && !any_alpha) {
        for (y = 0; y < height; y++) {
            const uint8_t *mrow = has_and ? data + and_off + and_stride * (size_t)(height - 1 - y) : NULL;
            for (x = 0; x < width; x++) {
                int transparent = mrow != NULL && ((mrow[x / 8] >> (7 - (x & 7))) & 1);
                out[((size_t)y * (size_t)width + (size_t)x) * 4 + 3] = transparent ? 0 : 255;
            }
        }
    }
    *rgba = out;
    *w = width;
    *h = height;
    return 0;
}

int exe_icon_decode_image(const uint8_t *data, size_t size, uint8_t **rgba, int *w, int *h)
{
    static const uint8_t png_sig[8] = {0x89, 'P', 'N', 'G', '\r', '\n', 0x1A, '\n'};

    if (data == NULL || size < 40) {
        return -1;
    }
    if (memcmp(data, png_sig, 8) == 0) {
        return decode_png(data, size, rgba, w, h);
    }
    return decode_dib(data, size, rgba, w, h);
}

int exe_icon_from_memory(const uint8_t *data, size_t size, uint8_t **rgba, int *w, int *h)
{
    Pe pe;
    size_t goff;
    uint32_t gsize, count, i, j;
    Buf g;
    struct {
        uint32_t id, score;
    } cand[64], t;

    *rgba = NULL;
    if (pe_open(&pe, data, size) != 0 || find_resource(&pe, RT_GROUP_ICON, -1, &goff, &gsize) != 0) {
        return -1;
    }
    g.d = data + goff;
    g.n = gsize;
    if (rd16(&g, 4, &count) != 0 || count == 0 || count > 64) {
        return -1;
    }
    /* GRPICONDIR entries: width (0 = 256), height, colours, reserved,
     * planes, bit count, bytes, RT_ICON id. Best = largest, then deepest. */
    for (i = 0; i < count; i++) {
        size_t e = 6 + (size_t)i * 14;
        uint32_t bits, id;

        if (rd16(&g, e + 6, &bits) != 0 || rd16(&g, e + 12, &id) != 0) {
            return -1;
        }
        cand[i].id = id;
        cand[i].score = ((uint32_t)(g.d[e] ? g.d[e] : 256) << 8) | (bits & 0xFF);
    }
    for (i = 1; i < count; i++) {
        for (j = i; j > 0 && cand[j].score > cand[j - 1].score; j--) {
            t = cand[j];
            cand[j] = cand[j - 1];
            cand[j - 1] = t;
        }
    }
    /* The first image that decodes wins. */
    for (i = 0; i < count; i++) {
        size_t ioff;
        uint32_t isize;

        if (find_resource(&pe, RT_ICON, (int64_t)cand[i].id, &ioff, &isize) == 0 &&
            exe_icon_decode_image(data + ioff, isize, rgba, w, h) == 0) {
            return 0;
        }
    }
    return -1;
}

int exe_icon_from_file(const char *path, uint8_t **rgba, int *w, int *h)
{
    FILE *f = fopen(path, "rb");
    long len;
    uint8_t *data;
    int rc;

    *rgba = NULL;
    if (f == NULL) {
        return -1;
    }
    if (fseek(f, 0, SEEK_END) != 0 || (len = ftell(f)) < 64 || (unsigned long)len > EXE_MAX_FILE ||
        fseek(f, 0, SEEK_SET) != 0) {
        fclose(f);
        return -1;
    }
    data = (uint8_t *)malloc((size_t)len);
    if (data == NULL || fread(data, 1, (size_t)len, f) != (size_t)len) {
        free(data);
        fclose(f);
        return -1;
    }
    fclose(f);
    rc = exe_icon_from_memory(data, (size_t)len, rgba, w, h);
    free(data);
    return rc;
}
