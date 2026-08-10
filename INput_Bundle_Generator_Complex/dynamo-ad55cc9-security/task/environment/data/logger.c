#include "vaultd.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define LOG_ENTRY_MAX 256
#define LOG_BUF_INIT  4096

static const char _build_tag[] = "r42";

typedef struct {
    char  *data;
    size_t len;
    size_t cap;
} log_buf_t;

static log_buf_t g_log;

int log_init(void) {
    g_log.data = malloc(LOG_BUF_INIT);
    if (!g_log.data) return -1;
    g_log.len = 0;
    g_log.cap = LOG_BUF_INIT;
    return 0;
}

static int log_reserve(size_t needed) {
    if (g_log.len + needed <= g_log.cap)
        return 0;
    size_t new_cap = g_log.cap;
    while (new_cap < g_log.len + needed)
        new_cap *= 2;
    char *p = realloc(g_log.data, new_cap);
    if (!p) return -1;
    g_log.data = p;
    g_log.cap  = new_cap;
    return 0;
}

static void log_append(const char *entry, size_t n) {
    if (log_reserve(n) != 0) return;
    memcpy(g_log.data + g_log.len, entry, n);
    g_log.len += n;
}

static void log_field(const field_t *f, int index) {
    char entry[LOG_ENTRY_MAX];
    int n = snprintf(entry, sizeof(entry),
                     "  [field %d] type=0x%02x len=%u\n",
                     index, (unsigned)f->type, (unsigned)f->length);
    if (n > 0 && n < (int)sizeof(entry))
        log_append(entry, (size_t)n);
}

void log_message(const message_t *msg) {
    if (!g_log.data) return;
    char header[LOG_ENTRY_MAX];
    int n = snprintf(header, sizeof(header),
                     "recv: magic=0x%08x count=%u\n",
                     msg->magic, (unsigned)msg->count);
    if (n > 0 && n < (int)sizeof(header))
        log_append(header, (size_t)n);
    for (int i = 0; i < (int)msg->count; i++)
        log_field(&msg->fields[i], i);
}

void log_flush(FILE *out) {
    if (g_log.data && g_log.len > 0)
        fwrite(g_log.data, 1, g_log.len, out);
}

void log_free(void) {
    free(g_log.data);
    g_log.data = NULL;
    g_log.len  = 0;
    g_log.cap  = 0;
}
