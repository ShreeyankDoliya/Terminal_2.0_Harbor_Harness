#include "vaultd.h"
#include <stdlib.h>
#include <string.h>
#include <stdio.h>

int parse_message(const uint8_t *buf, size_t buf_len, message_t *msg) {
    if (buf_len < 14) return -1;

    uint32_t magic;
    memcpy(&magic, buf, 4);
    if (magic != MAGIC_HEADER) return -1;

    uint16_t count;
    memcpy(&count, buf + 4, 2);
    if (count < MIN_FIELDS || count > MAX_FIELDS) return -1;

    uint32_t expected_crc;
    memcpy(&expected_crc, buf + 6, 4);

    msg->magic = magic;
    msg->count = count;

    size_t offset = 10;
    for (int i = 0; i < count; i++) {
        if (offset + 3 > buf_len) return -1;

        uint8_t  type   = buf[offset];
        uint16_t length;
        memcpy(&length, buf + offset + 1, 2);

        offset += 3;

        if (type == COMPRESSED_TYPE) {
            if (length != 2) {
                fprintf(stderr, "field %d: invalid field length: %u\n",
                        i, (unsigned)length);
                for (int j = 0; j < i; j++) free(msg->fields[j].value);
                return -1;
            }
        } else if (length > MAX_FIELD_LEN) {
            fprintf(stderr, "field %d: length %u exceeds limit\n", i, (unsigned)length);
            for (int j = 0; j < i; j++) free(msg->fields[j].value);
            return -1;
        }

        if (offset + length > buf_len) return -1;

        msg->fields[i].type   = type;
        msg->fields[i].length = length;
        if (length > 0) {
            msg->fields[i].value = malloc(length);
            if (!msg->fields[i].value) {
                for (int j = 0; j < i; j++) free(msg->fields[j].value);
                return -1;
            }
            memcpy(msg->fields[i].value, buf + offset, length);
        } else {
            msg->fields[i].value = NULL;
        }

        offset += length;
    }

    /* Message integrity: standard CRC-32 (reflected, poly 0xEDB88320, init/final 0xFFFFFFFF).
     * Covers magic+count (buf[0..5]) and all field bytes (buf[10..offset-1]); the 4 CRC bytes
     * at buf[6..9] and the trailing footer are excluded. */
    uint32_t actual_crc = 0xFFFFFFFFu;
    for (size_t i = 0; i < 6; i++) {
        actual_crc ^= buf[i];
        for (int b = 0; b < 8; b++)
            actual_crc = (actual_crc & 1u) ? ((actual_crc >> 1) ^ 0xEDB88320u) : (actual_crc >> 1);
    }
    for (size_t i = 10; i < offset; i++) {
        actual_crc ^= buf[i];
        for (int b = 0; b < 8; b++)
            actual_crc = (actual_crc & 1u) ? ((actual_crc >> 1) ^ 0xEDB88320u) : (actual_crc >> 1);
    }
    actual_crc ^= 0xFFFFFFFFu;

    if (actual_crc != expected_crc) {
        free_message(msg);
        return -1;
    }

    if (offset + 4 > buf_len) return -1;
    uint32_t footer;
    memcpy(&footer, buf + offset, 4);
    if (footer != MAGIC_FOOTER) {
        free_message(msg);
        return -1;
    }
    msg->footer = footer;

    /* Leading-field session token: field[0] must be a type-0x01 record whose
     * 4-byte value carries the session key, otherwise the message is rejected. */
    if (msg->fields[0].type != 0x01 || msg->fields[0].length != 4 ||
        msg->fields[0].value == NULL) {
        free_message(msg);
        return -1;
    }
    uint32_t token;
    memcpy(&token, msg->fields[0].value, 4);
    /* The required token is derived at parse time from the header magic:
     * rotate-left 13, then xor the session salt.  No literal token is stored,
     * so it cannot be lifted from a single disassembled immediate. */
    uint32_t magic32 = MAGIC_HEADER;
    uint32_t expected = ((magic32 << 13) | (magic32 >> 19)) ^ SESSION_SALT;
    if (token != expected) {
        free_message(msg);
        return -1;
    }

    return 0;
}

void free_message(message_t *msg) {
    for (int i = 0; i < msg->count; i++) {
        free(msg->fields[i].value);
    }
}
