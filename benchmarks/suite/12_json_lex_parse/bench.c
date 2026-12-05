// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

typedef struct {
    char *data;
    int64_t len;
    int64_t cap;
} StrBuf;

static int64_t now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (int64_t)ts.tv_sec * 1000000000LL + (int64_t)ts.tv_nsec;
}

static void sb_init(StrBuf *sb, int64_t cap) {
    sb->data = malloc((size_t)cap);
    sb->len = 0;
    sb->cap = cap;
    sb->data[0] = 0;
}

static void sb_free(StrBuf *sb) { free(sb->data); }

static void sb_grow(StrBuf *sb, int64_t need) {
    int64_t ncap = sb->cap * 2;
    while (ncap < need) ncap *= 2;
    sb->data = realloc(sb->data, (size_t)ncap);
    sb->cap = ncap;
}

static inline void sb_push_byte(StrBuf *sb, char b) {
    if (sb->len + 2 > sb->cap) sb_grow(sb, sb->len + 2);
    sb->data[sb->len++] = b;
    sb->data[sb->len] = 0;
}

static void sb_push_cstr(StrBuf *sb, const char *s) {
    int64_t n = (int64_t)strlen(s);
    if (sb->len + n + 1 > sb->cap) sb_grow(sb, sb->len + n + 1);
    memcpy(sb->data + sb->len, s, (size_t)n);
    sb->len += n;
    sb->data[sb->len] = 0;
}

static void sb_push_i64(StrBuf *sb, int64_t v) {
    char tmp[32];
    if (v == 0) { sb_push_byte(sb, '0'); return; }
    int neg = v < 0;
    uint64_t u = neg ? (0ULL - (uint64_t)v) : (uint64_t)v;
    int idx = 32;
    while (u > 0) {
        tmp[--idx] = (char)('0' + (u % 10ULL));
        u /= 10ULL;
    }
    if (neg) tmp[--idx] = '-';
    int cnt = 32 - idx;
    if (sb->len + cnt + 1 > sb->cap) sb_grow(sb, sb->len + cnt + 1);
    memcpy(sb->data + sb->len, tmp + idx, (size_t)cnt);
    sb->len += cnt;
    sb->data[sb->len] = 0;
}

static void build_json(StrBuf *sb, int64_t n_recs) {
    sb_push_byte(sb, '[');
    for (int64_t i = 0; i < n_recs; i++) {
        if (i > 0) sb_push_byte(sb, ',');
        int64_t val = ((i * 7919) % 200001) - 100000;
        sb_push_cstr(sb, "{\"id\":");
        sb_push_i64(sb, i);
        sb_push_cstr(sb, ",\"val\":");
        sb_push_i64(sb, val);
        sb_push_cstr(sb, ",\"tag\":\"item_");
        sb_push_i64(sb, i % 997);
        sb_push_cstr(sb, "\",\"arr\":[");
        sb_push_i64(sb, i & 255);
        sb_push_byte(sb, ',');
        sb_push_i64(sb, (i * 3) & 255);
        sb_push_byte(sb, ',');
        sb_push_i64(sb, (i * 7) & 255);
        sb_push_byte(sb, ',');
        sb_push_i64(sb, (i * 11) & 255);
        sb_push_cstr(sb, "]}");
    }
    sb_push_byte(sb, ']');
}

static uint64_t fnv1a(const uint8_t *p, int64_t len) {
    uint64_t h = 0xcbf29ce484222325ULL;
    const uint64_t prime = 0x00000100000001b3ULL;
    for (int64_t i = 0; i < len; i++) h = (h ^ (uint64_t)p[i]) * prime;
    return h;
}

__attribute__((noinline))
static int64_t parse_json_pass(const uint8_t *data, int64_t len, StrBuf *out_sb) {
    out_sb->len = 0;
    out_sb->data[0] = 0;
    int64_t tok_cnt = 0, str_acc = 0, num_cnt = 0, num_sum = 0;

    int64_t i = 0;
    while (i < len) {
        uint8_t ch = data[i];
        if (ch == ' ' || ch == '\n' || ch == '\r' || ch == '\t') {
            i++;
            continue;
        }
        if (ch == '{' || ch == '}' || ch == '[' || ch == ']' || ch == ':' || ch == ',') {
            tok_cnt++;
            i++;
        } else if (ch == '"') {
            i++;
            int64_t start = i;
            while (i < len && data[i] != '"') i++;
            str_acc += (i - start);
            if (i < len) i++;
        } else if (ch == '-' || (ch >= '0' && ch <= '9')) {
            int neg = 0;
            if (ch == '-') { neg = 1; i++; }
            int64_t v = 0;
            while (i < len && data[i] >= '0' && data[i] <= '9') {
                v = v * 10 + (int64_t)(data[i] - '0');
                i++;
            }
            if (neg) v = -v;
            num_sum += v;
            num_cnt++;
            if ((num_cnt & 63) == 0) {
                if (out_sb->len > 0) sb_push_byte(out_sb, ',');
                sb_push_i64(out_sb, v);
            }
        } else {
            i++;
        }
    }
    uint64_t h = fnv1a((const uint8_t *)out_sb->data, out_sb->len);
    int64_t hu = (int64_t)(h & 0x7FFFFFFFFFFFFFFFULL);
    return (num_sum ^ ((tok_cnt + str_acc) * 131) ^ hu) & 0x7FFFFFFFFFFFFFFFLL;
}

int main(void) {
    StrBuf doc, out_sb;
    sb_init(&doc, 8 * 1024 * 1024);
    build_json(&doc, 120000);
    sb_init(&out_sb, 131072);

    int64_t t0 = now_ns();
    int64_t chk = 0;
    for (int rep = 0; rep < 3; rep++) {
        chk ^= parse_json_pass((const uint8_t *)doc.data, doc.len, &out_sb);
    }
    int64_t dt_ns = now_ns() - t0;

    printf("time_ms=%.3f json_bytes=%lld checksum=%lld\n",
           (double)dt_ns / 1e6, (long long)doc.len, (long long)chk);
    sb_free(&doc);
    sb_free(&out_sb);
    return 0;
}
