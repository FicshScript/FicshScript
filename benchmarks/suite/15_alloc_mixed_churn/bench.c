// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

typedef struct {
    int64_t k, v, w;
} Rec;

typedef struct {
    Rec *data;
    int64_t len;
    int64_t cap;
} VecRec;

static int64_t now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (int64_t)ts.tv_sec * 1000000000LL + (int64_t)ts.tv_nsec;
}

__attribute__((noinline))
static int64_t bench_mixed_churn(int64_t cycles) {
    const int64_t sizes[8] = {24, 48, 96, 192, 384, 768, 1536, 4096};
    uint8_t *ring[1024];
    int64_t rsz[1024];
    for (int i = 0; i < 1024; i++) { ring[i] = NULL; rsz[i] = 0; }

    int64_t acc = 0;
    uint64_t st = 0xCAFEBABE12345678ULL;
    for (int64_t c = 0; c < cycles; c++) {
        st ^= st << 13; st ^= st >> 7; st ^= st << 17;
        int64_t slot = (int64_t)(st & 1023ULL);
        if (ring[slot] != NULL) {
            uint8_t *old_p = ring[slot];
            int64_t old_sz = rsz[slot];
            acc += (int64_t)old_p[0] + (int64_t)old_p[old_sz >> 1] + (int64_t)old_p[old_sz - 1];
            free(old_p);
            ring[slot] = NULL;
        }
        int64_t sz = sizes[(st >> 10) & 7ULL];
        uint8_t *p = malloc((size_t)sz);
        p[0] = (uint8_t)(c & 255);
        p[sz >> 1] = (uint8_t)((c * 3) & 255);
        p[sz - 1] = (uint8_t)((c * 7) & 255);
        ring[slot] = p;
        rsz[slot] = sz;
    }
    for (int i = 0; i < 1024; i++) {
        if (ring[i] != NULL) {
            uint8_t *p = ring[i];
            int64_t sz = rsz[i];
            acc += (int64_t)p[0] + (int64_t)p[sz >> 1] + (int64_t)p[sz - 1];
            free(p);
        }
    }
    return acc;
}

__attribute__((noinline))
static int64_t bench_vec_scan(int64_t n, int64_t reps) {
    VecRec v;
    v.cap = 16;
    v.len = 0;
    v.data = malloc((size_t)v.cap * sizeof(Rec));
    for (int64_t i = 0; i < n; i++) {
        if (v.len >= v.cap) {
            v.cap *= 2;
            v.data = realloc(v.data, (size_t)v.cap * sizeof(Rec));
        }
        v.data[v.len++] = (Rec){i, (i * 7 + 3) & 1023, (i * 13 + 5) & 1023};
    }
    int64_t sum = 0;
    for (int64_t r = 0; r < reps; r++) {
        for (int64_t i = 0; i < n; i++) {
            sum += (v.data[i].k + v.data[i].v + v.data[i].w) & 1023;
        }
    }
    free(v.data);
    return sum;
}

int main(void) {
    int64_t t0 = now_ns();
    int64_t c1 = bench_mixed_churn(500000);
    int64_t c2 = bench_vec_scan(65536, 250);
    int64_t dt_ns = now_ns() - t0;
    printf("time_ms=%.3f checksum=%lld\n", (double)dt_ns / 1e6, (long long)(c1 + c2));
    return 0;
}
