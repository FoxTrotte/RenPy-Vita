/*
 * Ren'Py compiled-script container reader (RPYC2), C port.
 *
 * Mirrors the "RENPY RPC2" container produced by renpy/script.py in the
 * pinned Ren'Py 8.5.3 tree (see docs/UPSTREAM_AUDIT.md section 2):
 *
 *     offset 0   "RENPY RPC2"                    10 bytes
 *     offset 10  up to 3 slot records (III LE):  36 bytes
 *                (slot, start, length); slot 0 terminates the table
 *     offset 46  zlib-compressed slot payloads
 *     end - 16   MD5 digest of the source .rpy (when present)
 *
 * A file that does not start with the magic is treated as the legacy
 * pre-RPYC2 layout: one zlib stream for slot 1.
 *
 * Safeness contract (docs/DECISIONS.md D-016): all inputs are treated as
 * untrusted. Every offset is bounds-checked with 64-bit arithmetic, slot
 * counts and numbers are range-checked before use, and decompression is
 * capped by the caller so a crafted file cannot exhaust memory. Nothing in
 * this file unpickles, imports or executes payload content.
 *
 * The device-facing Python reader lives in tools/rpyc/container.py; the
 * host test tests/host/test_rpyc_reader_c.py cross-checks this C port
 * against that reader on generated fixtures.
 */

#ifndef RENPYVITA_RPYC_READER_H
#define RENPYVITA_RPYC_READER_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define RPYC_MAX_SLOTS 3
#define RPYC_DIGEST_SIZE 16
#define RPYC_MAX_WARNINGS 4
#define RPYC_WARNING_SIZE 96

/* Container formats. */
#define RPYC_FORMAT_RPYC2 1
#define RPYC_FORMAT_LEGACY_V1 2

/* Error codes. rpyc_strerror() maps them to stable texts. */
#define RPYC_OK 0
#define RPYC_ERR_PARAM -1        /* NULL or zero-size arguments */
#define RPYC_ERR_SHORT -2        /* too small for the header */
#define RPYC_ERR_SLOT_TABLE -3   /* slot table violates the format */
#define RPYC_ERR_SLOT_RANGE -4   /* slot number outside 1..3 */
#define RPYC_ERR_SLOT_DUP -5     /* duplicate slot number */
#define RPYC_ERR_SLOT_LEN -6     /* zero-length slot */
#define RPYC_ERR_SLOT_START -7   /* slot starts inside the header */
#define RPYC_ERR_SLOT_EOF -9     /* slot range beyond end of file */
#define RPYC_ERR_NO_SLOTS -10    /* slot table empty */
#define RPYC_ERR_BAD_ZLIB -11    /* slot payload is not a valid zlib stream */
#define RPYC_ERR_OVERSIZE -12    /* payload exceeds the caller's cap */
#define RPYC_ERR_TRUNCATED -13   /* zlib stream ends before its content */
#define RPYC_ERR_MEMORY -14      /* output allocation failed */

typedef struct {
    uint32_t slot;
    uint32_t offset;
    uint32_t length;
} RpycSlotEntry;

typedef struct {
    int format;              /* RPYC_FORMAT_* */
    uint64_t file_size;
    RpycSlotEntry slots[RPYC_MAX_SLOTS];
    int slot_count;
    int has_digest;          /* trailing digest present and unclaimed */
    uint8_t digest[RPYC_DIGEST_SIZE];
    uint64_t data_offset;    /* where slot payloads start */
    char warnings[RPYC_MAX_WARNINGS][RPYC_WARNING_SIZE];
    int warning_count;
} RpycContainer;

/* Parse the container header without decompressing anything. */
int rpyc_parse(const uint8_t *data, size_t size, RpycContainer *out);

/* Find a slot entry; returns 1 when present, 0 when absent. */
int rpyc_find_slot(const RpycContainer *container, uint32_t slot,
                   RpycSlotEntry *out);

/*
 * Decompress one slot. Caller supplies the cap (max_payload) and frees the
 * returned buffer with free(). *out_trailing receives the number of input
 * bytes after the zlib stream (0 for a clean fit).
 */
int rpyc_decompress_slot(const uint8_t *data, size_t size,
                         const RpycSlotEntry *entry, size_t max_payload,
                         uint8_t **out_payload, size_t *out_payload_size,
                         size_t *out_trailing);

/* The slot Ren'Py prefers for script data: slot 2, then slot 1. Returns
 * RPYC_OK with *out_entry set, or RPYC_ERR_NO_SLOTS when neither exists. */
int rpyc_script_slot(const RpycContainer *container, RpycSlotEntry *out_entry);

const char *rpyc_strerror(int code);

#ifdef __cplusplus
}
#endif

#endif /* RENPYVITA_RPYC_READER_H */
