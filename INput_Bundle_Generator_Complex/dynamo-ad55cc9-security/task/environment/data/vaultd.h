#ifndef VAULTD_H
#define VAULTD_H

#include <stdint.h>
#include <stddef.h>
#include <stdio.h>

#define MAGIC_HEADER    0xAF1B2C3DU
#define MAGIC_FOOTER    0xE4F5A6B7U
#define SESSION_SALT    0x5F3E1A7CU

#define MIN_FIELDS      3
#define MAX_FIELDS      64
#define MAX_FIELD_LEN   4096
#define COMPRESSED_TYPE 0x02
#define FIELD_TAG_BYTES  3u  /* type(1) + length(2) */
#define RECORD_OVERHEAD  (FIELD_TAG_BYTES)

typedef struct {
    uint8_t  type;
    uint16_t length;
    uint8_t *value;
} field_t;

typedef struct {
    uint32_t magic;
    uint16_t count;
    field_t  fields[MAX_FIELDS];
    uint32_t footer;
} message_t;

int  parse_message(const uint8_t *buf, size_t buf_len, message_t *msg);
int  archive_fields(const message_t *msg, uint8_t **out, size_t *out_len);
void free_message(message_t *msg);

int  log_init(void);
void log_message(const message_t *msg);
void log_flush(FILE *out);
void log_free(void);

#endif
