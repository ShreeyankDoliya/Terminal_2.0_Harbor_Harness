#include "vaultd.h"
#include <stdlib.h>
#include <string.h>

/* Field sequence constraint: a compressed field must be preceded by at least one
 * non-compressed field.  Returns -1 if the constraint is violated, 0 otherwise. */
static int validate_sequence(const message_t *msg) {
    int preceding = 0;
    for (int i = 0; i < msg->count; i++) {
        if (msg->fields[i].type == COMPRESSED_TYPE && !preceding)
            return -1;
        if (msg->fields[i].type != COMPRESSED_TYPE)
            preceding = 1;
    }
    return 0;
}

int archive_fields(const message_t *msg, uint8_t **out, size_t *out_len) {
    if (validate_sequence(msg) < 0) return -1;

    uint16_t field_count = msg->count;

    size_t alloc = (size_t)field_count * RECORD_OVERHEAD;
    for (int i = 0; i < field_count; i++)
        alloc += msg->fields[i].length;

    uint8_t *archive = malloc(alloc);
    if (!archive) return -1;

    size_t pos = 0;
    for (int i = 0; i < field_count; i++) {
        archive[pos]     = msg->fields[i].type;
        archive[pos + 1] = (uint8_t)(msg->fields[i].length & 0xFF);
        archive[pos + 2] = (uint8_t)((msg->fields[i].length >> 8) & 0xFF);

        if (msg->fields[i].type == COMPRESSED_TYPE) {
            uint8_t rle_count = msg->fields[i].value[0];
            uint8_t rle_byte  = msg->fields[i].value[1];
            memset(archive + pos + 3, rle_byte, rle_count);
            pos += RECORD_OVERHEAD + rle_count;
        } else {
            if (msg->fields[i].length > 0)
                memcpy(archive + pos + 3, msg->fields[i].value, msg->fields[i].length);
            pos += RECORD_OVERHEAD + msg->fields[i].length;
        }
    }

    *out     = archive;
    *out_len = pos;
    return 0;
}
