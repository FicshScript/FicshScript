// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

#ifndef APP_H
#define APP_H

#include <stdbool.h>
#include <stdint.h>

#define NUM_LINES 120000
#define NUM_PASSES 3
#define MAX_SVCS 128
#define INTERN_CAP 512
#define ARENA_CAP 65536
#define HIST_BUCKETS 16

typedef struct {
    int64_t ts;
    int64_t svc_off;
    int64_t svc_len;
    int64_t code;
    int64_t lat_us;
    int64_t bytes;
} LogRecord;

typedef struct {
    uint8_t *arena;
    int64_t arena_len;
    int64_t arena_cap;
    uint64_t *slots_hash;
    int64_t *slots_off;
    int64_t *slots_len;
    int32_t *slots_id;
    int64_t cap;
    int64_t *svc_off;
    int64_t *svc_len;
    int32_t num_svcs;
    int32_t max_svcs;
} InternTable;

typedef struct {
    int32_t svc_id;
    int32_t pad;
    int64_t count;
    int64_t error_count;
    int64_t sum_lat;
    int64_t max_lat;
    int64_t sum_bytes;
    int64_t hist[16];
} ServiceAgg;

typedef struct {
    ServiceAgg *items;
    int64_t max_svcs;
    int64_t total_lines;
    int64_t kept_lines;
} AggTable;

typedef struct {
    uint8_t *data;
    int64_t len;
    int64_t cap;
} StrBuf;

uint64_t splitmix64(uint64_t *st);
uint64_t hash_fnv1a(const uint8_t *p, int64_t len);
void strbuf_init(StrBuf *sb, int64_t initial_cap);
void strbuf_free(StrBuf *sb);
void strbuf_reserve(StrBuf *sb, int64_t extra);
void strbuf_push_byte(StrBuf *sb, uint8_t b);
void strbuf_push_cstr(StrBuf *sb, const char *s);
void strbuf_push_i64(StrBuf *sb, int64_t v);

bool lex_line(const uint8_t *buf, int64_t len, int64_t *pos_ptr, LogRecord *rec);

bool intern_init(InternTable *t, int64_t cap, int64_t arena_cap, int32_t max_svcs);
void intern_reset(InternTable *t);
void intern_free(InternTable *t);
int32_t intern_str(InternTable *t, const uint8_t *buf, int64_t off, int64_t slen);
const uint8_t *intern_name_ptr(const InternTable *t, int32_t id);
int64_t intern_name_len(const InternTable *t, int32_t id);

bool filter_record(const LogRecord *rec, const uint8_t *svc_ptr, int64_t svc_len);

bool agg_init(AggTable *a, int64_t max_svcs);
void agg_reset(AggTable *a);
void agg_free(AggTable *a);
void agg_record(AggTable *a, int32_t svc_id, const LogRecord *rec);

uint64_t report_build(const AggTable *a, const InternTable *tbl, StrBuf *out_buf);

#endif
