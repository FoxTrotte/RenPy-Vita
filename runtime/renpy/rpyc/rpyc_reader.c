#include "runtime/renpy/rpyc/rpyc_reader.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include <zlib.h>

/* Format constants from the pinned renpy/script.py (docs/UPSTREAM_AUDIT.md
 * section 2). The slot table is little-endian "III" records; the Vita and
 * every host we test on are little-endian, but the loads below read bytes
 * explicitly so the code cannot silently depend on host byte order. */

static const char RPYC2_MAGIC[10] = { 'R', 'E', 'N', 'P', 'Y', ' ', 'R', 'P', 'C', '2' };
#define RPYC2_HEADER_SIZE 10
#define RPYC2_SLOT_RECORD_SIZE 12
#define RPYC2_DATA_OFFSET (RPYC2_HEADER_SIZE + RPYC2_SLOT_RECORD_SIZE * RPYC_MAX_SLOTS)

static uint32_t load_u32le(const uint8_t *p) {
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) |
           ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

static void add_warning(RpycContainer *out, const char *text) {
    if (out->warning_count < RPYC_MAX_WARNINGS) {
        snprintf(out->warnings[out->warning_count], RPYC_WARNING_SIZE, "%s", text);
        out->warning_count++;
    }
}

int rpyc_parse(const uint8_t *data, size_t size, RpycContainer *out) {
    if (data == NULL || out == NULL) {
        return RPYC_ERR_PARAM;
    }

    memset(out, 0, sizeof(*out));
    out->file_size = size;

    if (size < RPYC2_HEADER_SIZE) {
        return RPYC_ERR_SHORT;
    }

    if (memcmp(data, RPYC2_MAGIC, sizeof(RPYC2_MAGIC)) != 0) {
        /* Legacy layout: one zlib stream for slot 1, no digest convention. */
        out->format = RPYC_FORMAT_LEGACY_V1;
        out->data_offset = 0;
        out->slots[0].slot = 1;
        out->slots[0].offset = 0;
        out->slots[0].length = (uint32_t)size;
        out->slot_count = 1;
        return RPYC_OK;
    }

    out->format = RPYC_FORMAT_RPYC2;
    out->data_offset = RPYC2_DATA_OFFSET;

    int seen = 0; /* bitmask of slot numbers 1..3 */
    for (int index = 0; index < RPYC_MAX_SLOTS; ++index) {
        size_t pos = (size_t)RPYC2_HEADER_SIZE + (size_t)index * RPYC2_SLOT_RECORD_SIZE;
        if (pos + RPYC2_SLOT_RECORD_SIZE > size) {
            return RPYC_ERR_SLOT_TABLE;
        }
        uint32_t slot = load_u32le(data + pos);
        uint32_t start = load_u32le(data + pos + 4);
        uint32_t length = load_u32le(data + pos + 8);

        if (slot == 0) {
            break;
        }
        if (slot > RPYC_MAX_SLOTS) {
            return RPYC_ERR_SLOT_RANGE;
        }
        if (seen & (1 << slot)) {
            return RPYC_ERR_SLOT_DUP;
        }
        if (length == 0) {
            return RPYC_ERR_SLOT_LEN;
        }
        if (start < RPYC2_DATA_OFFSET) {
            return RPYC_ERR_SLOT_START;
        }
        if ((uint64_t)start + (uint64_t)length > (uint64_t)size) {
            return RPYC_ERR_SLOT_EOF;
        }

        seen |= (1 << slot);
        out->slots[out->slot_count].slot = slot;
        out->slots[out->slot_count].offset = start;
        out->slots[out->slot_count].length = length;
        out->slot_count++;
    }

    if (out->slot_count == 0) {
        return RPYC_ERR_NO_SLOTS;
    }

    /* Slots ascending by number, as tools/rpyc orders them. */
    for (int i = 1; i < out->slot_count; ++i) {
        RpycSlotEntry tmp = out->slots[i];
        int j = i - 1;
        while (j >= 0 && out->slots[j].slot > tmp.slot) {
            out->slots[j + 1] = out->slots[j];
            j--;
        }
        out->slots[j + 1] = tmp;
    }

    /* Overlap warning, matching tools/rpyc. */
    for (int i = 1; i < out->slot_count; ++i) {
        const RpycSlotEntry *prev = &out->slots[i - 1];
        const RpycSlotEntry *cur = &out->slots[i];
        if ((uint64_t)prev->offset + prev->length > (uint64_t)cur->offset) {
            char text[RPYC_WARNING_SIZE];
            snprintf(text, sizeof(text), "slots %u and %u overlap",
                     (unsigned)prev->slot, (unsigned)cur->slot);
            add_warning(out, text);
        }
    }

    /* Trailing digest: present unless a slot claims to cover it. */
    if (size >= RPYC_DIGEST_SIZE) {
        uint64_t digest_start = (uint64_t)size - RPYC_DIGEST_SIZE;
        int claimed = 0;
        for (int i = 0; i < out->slot_count; ++i) {
            const RpycSlotEntry *entry = &out->slots[i];
            if ((uint64_t)entry->offset + entry->length > digest_start) {
                claimed = 1;
                break;
            }
        }
        if (claimed) {
            char text[RPYC_WARNING_SIZE];
            snprintf(text, sizeof(text), "slot overlaps the trailing %d-byte digest",
                     RPYC_DIGEST_SIZE);
            add_warning(out, text);
        } else {
            memcpy(out->digest, data + digest_start, RPYC_DIGEST_SIZE);
            out->has_digest = 1;
        }
    }

    return RPYC_OK;
}

int rpyc_find_slot(const RpycContainer *container, uint32_t slot,
                   RpycSlotEntry *out) {
    if (container == NULL || out == NULL) {
        return 0;
    }
    for (int i = 0; i < container->slot_count; ++i) {
        if (container->slots[i].slot == slot) {
            *out = container->slots[i];
            return 1;
        }
    }
    return 0;
}

int rpyc_script_slot(const RpycContainer *container, RpycSlotEntry *out_entry) {
    if (container == NULL || out_entry == NULL) {
        return RPYC_ERR_PARAM;
    }
    if (rpyc_find_slot(container, 2, out_entry)) {
        return RPYC_OK;
    }
    if (rpyc_find_slot(container, 1, out_entry)) {
        return RPYC_OK;
    }
    return RPYC_ERR_NO_SLOTS;
}

int rpyc_decompress_slot(const uint8_t *data, size_t size,
                         const RpycSlotEntry *entry, size_t max_payload,
                         uint8_t **out_payload, size_t *out_payload_size,
                         size_t *out_trailing) {
    if (data == NULL || entry == NULL || out_payload == NULL ||
        out_payload_size == NULL || out_trailing == NULL || max_payload == 0) {
        return RPYC_ERR_PARAM;
    }

    *out_payload = NULL;
    *out_payload_size = 0;
    *out_trailing = 0;

    if (entry->offset > size) {
        return RPYC_ERR_SLOT_EOF;
    }
    if ((uint64_t)entry->length > (uint64_t)(size - entry->offset)) {
        return RPYC_ERR_SLOT_EOF;
    }
    /* entry->length is uint32_t and zlib's avail_in is also 32-bit on this
     * platform, so no further clamp is possible or needed. */

    /* One byte beyond the cap distinguishes "exactly full" from "over". */
    uint8_t *payload = (uint8_t *)malloc(max_payload + 1);
    if (payload == NULL) {
        return RPYC_ERR_MEMORY;
    }

    z_stream stream;
    memset(&stream, 0, sizeof(stream));
    stream.next_in = (Bytef *)(data + entry->offset);
    stream.avail_in = (uInt)entry->length;
    stream.next_out = payload;
    stream.avail_out = (uInt)(max_payload + 1);

    if (inflateInit(&stream) != Z_OK) {
        free(payload);
        return RPYC_ERR_MEMORY;
    }

    /* zlib updates next_out/avail_out/total_out itself; the loop only has to
     * classify why each call stopped. */
    int status;
    for (;;) {
        status = inflate(&stream, Z_NO_FLUSH);
        if (status == Z_STREAM_END || (status != Z_OK && status != Z_BUF_ERROR)) {
            break;
        }
        if (stream.avail_out == 0) {
            /* Output window filled with no end marker in sight: a genuine
             * oversize payload or a stream crafted never to end. Both exceed
             * the cap and are rejected without allocating more memory. */
            inflateEnd(&stream);
            free(payload);
            return RPYC_ERR_OVERSIZE;
        }
        if (stream.avail_in == 0) {
            /* Input exhausted, yet the zlib stream never signalled its end. */
            inflateEnd(&stream);
            free(payload);
            return RPYC_ERR_TRUNCATED;
        }
    }

    if (status != Z_STREAM_END) {
        inflateEnd(&stream);
        free(payload);
        if (status == Z_DATA_ERROR) {
            return RPYC_ERR_BAD_ZLIB;
        }
        if (stream.avail_out == 0) {
            return RPYC_ERR_OVERSIZE;
        }
        return RPYC_ERR_TRUNCATED;
    }

    inflateEnd(&stream);

    *out_payload = payload;
    *out_payload_size = (size_t)stream.total_out;
    *out_trailing = (size_t)stream.avail_in;
    return RPYC_OK;
}

const char *rpyc_strerror(int code) {
    switch (code) {
    case RPYC_OK: return "ok";
    case RPYC_ERR_PARAM: return "invalid argument";
    case RPYC_ERR_SHORT: return "file too short for a .rpyc header";
    case RPYC_ERR_SLOT_TABLE: return "slot table incomplete";
    case RPYC_ERR_SLOT_RANGE: return "slot number out of range";
    case RPYC_ERR_SLOT_DUP: return "duplicate slot number";
    case RPYC_ERR_SLOT_LEN: return "slot has zero length";
    case RPYC_ERR_SLOT_START: return "slot starts inside the header";
    case RPYC_ERR_SLOT_EOF: return "slot range beyond end of file";
    case RPYC_ERR_NO_SLOTS: return "slot table is empty";
    case RPYC_ERR_BAD_ZLIB: return "slot is not a valid zlib stream";
    case RPYC_ERR_OVERSIZE: return "slot decompresses past the safety cap";
    case RPYC_ERR_TRUNCATED: return "slot zlib stream is truncated";
    case RPYC_ERR_MEMORY: return "out of memory";
    default: return "unknown error";
    }
}
