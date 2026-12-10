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

#define CORPUS_BYTES (12 * 1024 * 1024)
#define NUM_CLASSES 13
#define NUM_STATES 18
#define DFA_DEAD 255

#define TOK_NONE 0
#define TOK_IDENT 1
#define TOK_HEX 2
#define TOK_INT 3
#define TOK_IPV4 4
#define TOK_OP 5
#define TOK_WS 6

typedef struct {
    uint8_t cls[256];
    uint8_t accept[NUM_STATES];
    uint8_t trans[NUM_STATES * NUM_CLASSES];
} DfaTables;

typedef struct {
    uint64_t hash;
    uint32_t off;
    uint32_t len;
    uint64_t count;
} StrEntry;

typedef struct {
    StrEntry *entries;
    int64_t cap;
    int64_t len;
    uint8_t *arena;
    int64_t arena_len;
    int64_t arena_cap;
} StrMap;

static int64_t now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (int64_t)ts.tv_sec * 1000000000LL + (int64_t)ts.tv_nsec;
}

static inline uint64_t splitmix64(uint64_t *state) {
    *state += 0x9E3779B97F4A7C15ULL;
    uint64_t z = *state;
    z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9ULL;
    z = (z ^ (z >> 27)) * 0x94D049BB133111EBULL;
    return z ^ (z >> 31);
}

static inline uint64_t mix64(uint64_t x) {
    uint64_t z = x + 0x9E3779B97F4A7C15ULL;
    z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9ULL;
    z = (z ^ (z >> 27)) * 0x94D049BB133111EBULL;
    return z ^ (z >> 31);
}

static void init_dfa(DfaTables *t) {
    for (int i = 0; i < 256; i++) {
        uint8_t c = 12;
        if (i == ' ' || i == '\t' || i == '\n' || i == '\r') {
            c = 0;
        } else if (i == '0') {
            c = 1;
        } else if (i >= '1' && i <= '9') {
            c = 2;
        } else if ((i >= 'a' && i <= 'f') || (i >= 'A' && i <= 'F')) {
            c = 3;
        } else if (i == 'x' || i == 'X') {
            c = 4;
        } else if ((i >= 'g' && i <= 'z') || (i >= 'G' && i <= 'Z') || i == '_') {
            c = 5;
        } else if (i == '.') {
            c = 6;
        } else if (i == '+' || i == '-') {
            c = 7;
        } else if (i == '=') {
            c = 8;
        } else if (i == '!' || i == '<' || i == '>') {
            c = 9;
        } else if (i == '&') {
            c = 10;
        } else if (i == '|') {
            c = 11;
        }
        t->cls[i] = c;
    }

    for (int i = 0; i < NUM_STATES; i++) t->accept[i] = TOK_NONE;
    t->accept[1] = TOK_WS;
    t->accept[2] = TOK_INT;
    t->accept[3] = TOK_INT;
    t->accept[4] = TOK_IDENT;
    t->accept[5] = TOK_OP;
    t->accept[11] = TOK_HEX;
    t->accept[17] = TOK_IPV4;

    memset(t->trans, DFA_DEAD, sizeof(t->trans));
    // State 0 (START)
    t->trans[0 * NUM_CLASSES + 0] = 1;
    t->trans[0 * NUM_CLASSES + 1] = 2;
    t->trans[0 * NUM_CLASSES + 2] = 3;
    t->trans[0 * NUM_CLASSES + 3] = 4;
    t->trans[0 * NUM_CLASSES + 4] = 4;
    t->trans[0 * NUM_CLASSES + 5] = 4;
    t->trans[0 * NUM_CLASSES + 7] = 5;
    t->trans[0 * NUM_CLASSES + 8] = 6;
    t->trans[0 * NUM_CLASSES + 9] = 7;
    t->trans[0 * NUM_CLASSES + 10] = 8;
    t->trans[0 * NUM_CLASSES + 11] = 9;

    // State 1 (WS)
    t->trans[1 * NUM_CLASSES + 0] = 1;

    // State 2 (ZERO)
    t->trans[2 * NUM_CLASSES + 1] = 3;
    t->trans[2 * NUM_CLASSES + 2] = 3;
    t->trans[2 * NUM_CLASSES + 4] = 10;
    t->trans[2 * NUM_CLASSES + 6] = 12;

    // State 3 (INT)
    t->trans[3 * NUM_CLASSES + 1] = 3;
    t->trans[3 * NUM_CLASSES + 2] = 3;
    t->trans[3 * NUM_CLASSES + 6] = 12;

    // State 4 (IDENT)
    t->trans[4 * NUM_CLASSES + 1] = 4;
    t->trans[4 * NUM_CLASSES + 2] = 4;
    t->trans[4 * NUM_CLASSES + 3] = 4;
    t->trans[4 * NUM_CLASSES + 4] = 4;
    t->trans[4 * NUM_CLASSES + 5] = 4;

    // State 6..9 (2-char operators)
    t->trans[6 * NUM_CLASSES + 8] = 5;
    t->trans[7 * NUM_CLASSES + 8] = 5;
    t->trans[8 * NUM_CLASSES + 10] = 5;
    t->trans[9 * NUM_CLASSES + 11] = 5;

    // State 10 (HEX_PREFIX) & 11 (HEX)
    t->trans[10 * NUM_CLASSES + 1] = 11;
    t->trans[10 * NUM_CLASSES + 2] = 11;
    t->trans[10 * NUM_CLASSES + 3] = 11;
    t->trans[11 * NUM_CLASSES + 1] = 11;
    t->trans[11 * NUM_CLASSES + 2] = 11;
    t->trans[11 * NUM_CLASSES + 3] = 11;

    // States 12..17 (IPv4 dotted quad)
    t->trans[12 * NUM_CLASSES + 1] = 13;
    t->trans[12 * NUM_CLASSES + 2] = 13;
    t->trans[13 * NUM_CLASSES + 1] = 13;
    t->trans[13 * NUM_CLASSES + 2] = 13;
    t->trans[13 * NUM_CLASSES + 6] = 14;
    t->trans[14 * NUM_CLASSES + 1] = 15;
    t->trans[14 * NUM_CLASSES + 2] = 15;
    t->trans[15 * NUM_CLASSES + 1] = 15;
    t->trans[15 * NUM_CLASSES + 2] = 15;
    t->trans[15 * NUM_CLASSES + 6] = 16;
    t->trans[16 * NUM_CLASSES + 1] = 17;
    t->trans[16 * NUM_CLASSES + 2] = 17;
    t->trans[17 * NUM_CLASSES + 1] = 17;
    t->trans[17 * NUM_CLASSES + 2] = 17;
}

static int64_t write_u64_dec(uint8_t *dst, uint64_t v) {
    if (v == 0) {
        dst[0] = '0';
        return 1;
    }
    uint8_t tmp[24];
    int n = 0;
    while (v > 0) {
        tmp[n++] = (uint8_t)('0' + (v % 10));
        v /= 10;
    }
    for (int i = 0; i < n; i++) {
        dst[i] = tmp[n - 1 - i];
    }
    return n;
}

static int64_t write_ident(uint8_t *dst, uint64_t id) {
    static const char FIRST[] = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ_";
    static const char CONT[] = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_";
    uint64_t h = mix64(id + 1ULL);
    int len = 5 + (int)(h & 7ULL);
    dst[0] = (uint8_t)FIRST[(h >> 3) % 53ULL];
    for (int i = 1; i < len; i++) {
        uint64_t h2 = mix64(h ^ (uint64_t)i);
        dst[i] = (uint8_t)CONT[h2 % 63ULL];
    }
    return len;
}

static int64_t write_ipv4(uint8_t *dst, uint64_t id) {
    uint64_t h = mix64(id + 0x9E3779B97F4A7C15ULL);
    int64_t p = 0;
    p += write_u64_dec(dst + p, h & 255ULL);
    dst[p++] = '.';
    p += write_u64_dec(dst + p, (h >> 8) & 255ULL);
    dst[p++] = '.';
    p += write_u64_dec(dst + p, (h >> 16) & 255ULL);
    dst[p++] = '.';
    p += write_u64_dec(dst + p, (h >> 24) & 255ULL);
    return p;
}

static int64_t write_hex(uint8_t *dst, uint64_t h) {
    static const char HEX[] = "0123456789abcdefABCDEF";
    dst[0] = '0';
    dst[1] = 'x';
    int digits = 4 + (int)(h & 7ULL);
    uint64_t v = h >> 3;
    for (int i = 0; i < digits; i++) {
        if (i == 6) v = mix64(h);
        dst[2 + i] = (uint8_t)HEX[v % 22ULL];
        v = (v >> 4) ^ (v * 5ULL + 1ULL);
    }
    return 2 + digits;
}

static int64_t write_op(uint8_t *dst, uint64_t op_id) {
    static const char *OPS[8] = {"+", "-", "==", "!=", "<=", ">=", "&&", "||"};
    const char *s = OPS[op_id & 7ULL];
    dst[0] = (uint8_t)s[0];
    if (s[1] != '\0') {
        dst[1] = (uint8_t)s[1];
        return 2;
    }
    return 1;
}

static void generate_corpus(uint8_t *buf, int64_t total_len) {
    uint64_t rng = 0x5A17C0FFEE123456ULL;
    int64_t pos = 0;
    int64_t line_no = 0;
    uint8_t scratch[128];

    while (pos < total_len) {
        int64_t p = 0;
        p += write_ident(scratch + p, splitmix64(&rng) % 8192ULL);
        scratch[p++] = ' ';
        p += write_op(scratch + p, splitmix64(&rng));
        scratch[p++] = ' ';
        uint64_t r1 = splitmix64(&rng);
        if ((r1 & 1ULL) == 0ULL) {
            p += write_ipv4(scratch + p, (r1 >> 1) % 4096ULL);
        } else {
            p += write_hex(scratch + p, r1);
        }
        scratch[p++] = ' ';
        p += write_op(scratch + p, splitmix64(&rng));
        scratch[p++] = ' ';
        p += write_u64_dec(scratch + p, splitmix64(&rng) % 100000000ULL);
        scratch[p++] = ' ';
        p += write_ident(scratch + p, splitmix64(&rng) % 8192ULL);
        scratch[p++] = ((line_no & 1) == 0) ? '\n' : ' ';
        line_no++;

        if (pos + p <= total_len) {
            memcpy(buf + pos, scratch, (size_t)p);
            pos += p;
        } else {
            while (pos < total_len) {
                buf[pos++] = ' ';
            }
        }
    }
}

static void strmap_init(StrMap *m) {
    m->cap = 1024;
    m->len = 0;
    m->entries = (StrEntry *)calloc((size_t)m->cap, sizeof(StrEntry));
    m->arena_cap = 262144;
    m->arena_len = 0;
    m->arena = (uint8_t *)malloc((size_t)m->arena_cap);
    if (!m->entries || !m->arena) exit(1);
}

static void strmap_free(StrMap *m) {
    free(m->entries);
    free(m->arena);
}

static void strmap_rehash(StrMap *m) {
    int64_t new_cap = m->cap * 2;
    StrEntry *new_entries = (StrEntry *)calloc((size_t)new_cap, sizeof(StrEntry));
    if (!new_entries) exit(1);
    uint64_t mask = (uint64_t)(new_cap - 1);
    for (int64_t i = 0; i < m->cap; i++) {
        if (m->entries[i].len > 0) {
            uint64_t slot = m->entries[i].hash & mask;
            while (new_entries[slot].len > 0) {
                slot = (slot + 1ULL) & mask;
            }
            new_entries[slot] = m->entries[i];
        }
    }
    free(m->entries);
    m->entries = new_entries;
    m->cap = new_cap;
}

static inline uint64_t fnv1a(const uint8_t *p, int64_t len) {
    uint64_t h = 14695981039346656037ULL;
    for (int64_t i = 0; i < len; i++) {
        h ^= (uint64_t)p[i];
        h *= 1099511628211ULL;
    }
    return h;
}

static inline void strmap_inc(StrMap *m, const uint8_t *ptr, int64_t slen) {
    uint64_t h = fnv1a(ptr, slen);
    if ((m->len + 1) * 10 >= m->cap * 7) {
        strmap_rehash(m);
    }
    uint64_t mask = (uint64_t)(m->cap - 1);
    int64_t slot = (int64_t)(h & mask);
    for (;;) {
        StrEntry *e = &m->entries[slot];
        if (e->len == 0) {
            while (m->arena_len + slen > m->arena_cap) {
                m->arena_cap *= 2;
                uint8_t *np = (uint8_t *)realloc(m->arena, (size_t)m->arena_cap);
                if (!np) exit(1);
                m->arena = np;
            }
            memcpy(m->arena + m->arena_len, ptr, (size_t)slen);
            e->hash = h;
            e->off = (uint32_t)m->arena_len;
            e->len = (uint32_t)slen;
            e->count = 1;
            m->arena_len += slen;
            m->len++;
            return;
        }
        if (e->hash == h && (int64_t)e->len == slen &&
            memcmp(m->arena + e->off, ptr, (size_t)slen) == 0) {
            e->count++;
            return;
        }
        slot = (int64_t)(((uint64_t)slot + 1ULL) & mask);
    }
}

static inline uint64_t strmap_probe(const StrMap *m, const uint8_t *ptr, int64_t slen) {
    uint64_t h = fnv1a(ptr, slen);
    uint64_t mask = (uint64_t)(m->cap - 1);
    int64_t slot = (int64_t)(h & mask);
    for (;;) {
        const StrEntry *e = &m->entries[slot];
        if (e->len == 0) return 0;
        if (e->hash == h && (int64_t)e->len == slen &&
            memcmp(m->arena + e->off, ptr, (size_t)slen) == 0) {
            return e->count;
        }
        slot = (int64_t)(((uint64_t)slot + 1ULL) & mask);
    }
}

__attribute__((noinline))
static int64_t run_dfa_strmap(const DfaTables *dfa, const uint8_t *buf, int64_t len) {
    StrMap map;
    strmap_init(&map);

    uint64_t counts[7] = {0};
    int64_t pos = 0;
    while (pos < len) {
        int64_t tok_start = pos;
        uint8_t state = 0;
        uint8_t last_tok = TOK_NONE;
        int64_t last_end = pos;
        int64_t cur = pos;
        while (cur < len) {
            uint8_t c = dfa->cls[buf[cur]];
            uint8_t ns = dfa->trans[(size_t)state * NUM_CLASSES + c];
            if (ns == DFA_DEAD) break;
            state = ns;
            cur++;
            uint8_t acc = dfa->accept[state];
            if (acc != TOK_NONE) {
                last_tok = acc;
                last_end = cur;
            }
        }
        if (last_tok == TOK_NONE) {
            pos++;
            continue;
        }
        pos = last_end;
        counts[last_tok]++;
        if (last_tok == TOK_IDENT || last_tok == TOK_IPV4) {
            strmap_inc(&map, buf + tok_start, last_end - tok_start);
        }
    }

    uint64_t freq_hash = 0xCBF29CE484222325ULL;
    for (int64_t i = 0; i < map.cap; i++) {
        if (map.entries[i].len > 0) {
            uint64_t freq = strmap_probe(&map, map.arena + map.entries[i].off, (int64_t)map.entries[i].len);
            freq_hash = freq_hash * 0x9E3779B97F4A7C15ULL +
                        (map.entries[i].hash ^ (freq << 7) ^ ((uint64_t)map.entries[i].len << 3));
        }
    }

    uint64_t chk = freq_hash ^ (uint64_t)map.len ^ (uint64_t)map.arena_len;
    for (int t = 1; t <= 6; t++) {
        chk = (chk * 131ULL) ^ counts[t];
    }

    strmap_free(&map);
    return (int64_t)(chk & 0x7FFFFFFFFFFFFFFFULL);
}

int main(void) {
    DfaTables dfa;
    init_dfa(&dfa);
    uint8_t *corpus = (uint8_t *)malloc(CORPUS_BYTES);
    if (!corpus) return 1;
    generate_corpus(corpus, CORPUS_BYTES);

    int64_t t0 = now_ns();
    int64_t chk = run_dfa_strmap(&dfa, corpus, CORPUS_BYTES);
    int64_t dt_ns = now_ns() - t0;

    printf("time_ms=%.3f checksum=%lld\n", (double)dt_ns / 1e6, (long long)chk);
    free(corpus);
    return 0;
}
