// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

#include "c_mods/app.h"
#include <stdlib.h>
#include <string.h>

uint64_t splitmix64(uint64_t *st) {
    *st += 0x9E3779B97F4A7C15ULL;
    uint64_t z = *st;
    z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9ULL;
    z = (z ^ (z >> 27)) * 0x94D049BB133111EBULL;
    return z ^ (z >> 31);
}

uint64_t hash_fnv1a(const uint8_t *p, int64_t len) {
    uint64_t h = 0xcbf29ce484222325ULL;
    const uint64_t prime = 0x00000100000001b3ULL;
    for (int64_t i = 0; i < len; i++) {
        h = (h ^ (uint64_t)p[i]) * prime;
    }
    return h;
}

void strbuf_init(StrBuf *sb, int64_t initial_cap) {
    int64_t c = initial_cap < 32 ? 32 : initial_cap;
    sb->data = (uint8_t *)malloc((size_t)c);
    sb->len = 0;
    sb->cap = c;
    if (sb->data) sb->data[0] = 0;
}

void strbuf_free(StrBuf *sb) {
    free(sb->data);
    sb->data = NULL;
    sb->len = 0;
    sb->cap = 0;
}

static void strbuf_grow(StrBuf *sb, int64_t need) {
    int64_t ncap = sb->cap * 2;
    if (ncap < 32) ncap = 32;
    while (ncap < need) ncap *= 2;
    uint8_t *nd = (uint8_t *)realloc(sb->data, (size_t)ncap);
    if (!nd) return;
    sb->data = nd;
    sb->cap = ncap;
    sb->data[sb->len] = 0;
}

void strbuf_reserve(StrBuf *sb, int64_t extra) {
    int64_t need = sb->len + extra + 1;
    if (need > sb->cap) strbuf_grow(sb, need);
}

void strbuf_push_byte(StrBuf *sb, uint8_t b) {
    if (sb->len + 2 > sb->cap) strbuf_grow(sb, sb->len + 2);
    sb->data[sb->len++] = b;
    sb->data[sb->len] = 0;
}

void strbuf_push_cstr(StrBuf *sb, const char *s) {
    int64_t n = (int64_t)strlen(s);
    strbuf_reserve(sb, n);
    memcpy(sb->data + sb->len, s, (size_t)n);
    sb->len += n;
    sb->data[sb->len] = 0;
}

void strbuf_push_i64(StrBuf *sb, int64_t v) {
    if (v == 0) {
        strbuf_push_byte(sb, '0');
        return;
    }
    uint8_t tmp[32];
    bool neg = v < 0;
    uint64_t u = neg ? (0ULL - (uint64_t)v) : (uint64_t)v;
    int idx = 32;
    while (u > 0) {
        tmp[--idx] = (uint8_t)('0' + (u % 10ULL));
        u /= 10ULL;
    }
    if (neg) tmp[--idx] = '-';
    int cnt = 32 - idx;
    strbuf_reserve(sb, cnt);
    memcpy(sb->data + sb->len, tmp + idx, (size_t)cnt);
    sb->len += cnt;
    sb->data[sb->len] = 0;
}
