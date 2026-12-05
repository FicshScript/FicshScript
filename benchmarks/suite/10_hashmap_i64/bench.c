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
    int64_t *keys;
    int64_t *vals;
    uint8_t *used;
    int64_t cap;
    int64_t len;
} MapI64;

static int64_t now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (int64_t)ts.tv_sec * 1000000000LL + (int64_t)ts.tv_nsec;
}

static void map_init(MapI64 *m, int64_t cap_pow2) {
    int64_t c = 16;
    while (c < cap_pow2) c <<= 1;
    m->keys = malloc((size_t)c * sizeof(int64_t));
    m->vals = malloc((size_t)c * sizeof(int64_t));
    m->used = calloc((size_t)c, 1);
    m->cap = c;
    m->len = 0;
}

static void map_free(MapI64 *m) {
    free(m->keys);
    free(m->vals);
    free(m->used);
}

static inline void map_put(MapI64 *m, int64_t key, int64_t val) {
    int64_t mask = m->cap - 1;
    uint64_t h = (uint64_t)key * 0x9E3779B97F4A7C15ULL;
    int64_t slot = (int64_t)(h ^ (h >> 30)) & mask;
    for (int64_t probes = 0; probes < m->cap; probes++) {
        if (m->used[slot] == 0) {
            m->used[slot] = 1;
            m->keys[slot] = key;
            m->vals[slot] = val;
            m->len++;
            return;
        }
        if (m->keys[slot] == key) {
            m->vals[slot] = val;
            return;
        }
        slot = (slot + 1) & mask;
    }
}

static inline int map_get(const MapI64 *m, int64_t key, int64_t *out) {
    int64_t mask = m->cap - 1;
    uint64_t h = (uint64_t)key * 0x9E3779B97F4A7C15ULL;
    int64_t slot = (int64_t)(h ^ (h >> 30)) & mask;
    for (int64_t probes = 0; probes < m->cap; probes++) {
        if (m->used[slot] == 0) return 0;
        if (m->keys[slot] == key) {
            *out = m->vals[slot];
            return 1;
        }
        slot = (slot + 1) & mask;
    }
    return 0;
}

__attribute__((noinline))
static int64_t run_hashmap_round(const int64_t *ins_keys, int64_t n_ins, const int64_t *qry_keys, int64_t n_qry) {
    MapI64 m;
    map_init(&m, 1048576);
    for (int64_t i = 0; i < n_ins; i++) {
        map_put(&m, ins_keys[i], i * 31 + 7);
    }
    int64_t sum = 0;
    int64_t hits = 0;
    int64_t val = 0;
    for (int64_t q = 0; q < n_qry; q++) {
        if (map_get(&m, qry_keys[q], &val)) {
            sum += val;
            hits++;
        }
    }
    map_free(&m);
    return sum + hits;
}

int main(void) {
    const int64_t n_ins = 500000;
    const int64_t n_qry = 2000000;
    int64_t *ins_keys = malloc((size_t)n_ins * sizeof(int64_t));
    int64_t *qry_keys = malloc((size_t)n_qry * sizeof(int64_t));

    uint64_t st = 0x123456789ABCDEF0ULL;
    for (int64_t i = 0; i < n_ins; i++) {
        st ^= st << 13; st ^= st >> 7; st ^= st << 17;
        ins_keys[i] = (int64_t)st;
    }
    uint64_t st2 = 0xFEDCBA9876543210ULL;
    for (int64_t q = 0; q < n_qry; q++) {
        st2 ^= st2 << 13; st2 ^= st2 >> 7; st2 ^= st2 << 17;
        if ((q & 1) == 0) {
            int64_t idx = (int64_t)((st2 >> 8) % (uint64_t)n_ins);
            qry_keys[q] = ins_keys[idx];
        } else {
            qry_keys[q] = (int64_t)(st2 ^ 0x5555555555555555ULL);
        }
    }

    int64_t t0 = now_ns();
    int64_t acc = 0;
    for (int rep = 0; rep < 3; rep++) {
        acc += run_hashmap_round(ins_keys, n_ins, qry_keys, n_qry);
    }
    int64_t dt_ns = now_ns() - t0;

    printf("time_ms=%.3f checksum=%lld\n", (double)dt_ns / 1e6, (long long)acc);
    free(ins_keys); free(qry_keys);
    return 0;
}
