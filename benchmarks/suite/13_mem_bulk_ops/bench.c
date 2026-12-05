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

static int64_t now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (int64_t)ts.tv_sec * 1000000000LL + (int64_t)ts.tv_nsec;
}

__attribute__((noinline))
static int64_t run_bulk_round(const uint8_t *a, uint8_t *b, uint8_t *c, int64_t sz, int64_t reps) {
    int64_t acc = 0;
    int64_t mask = sz - 1;
    for (int64_t r = 0; r < reps; r++) {
        memcpy(b, a, (size_t)sz);
        memset(c, 0, (size_t)sz);
        if (memcmp(a, b, (size_t)sz) == 0) acc += 1;
        if (memcmp(a, c, (size_t)sz) != 0) acc += 2;
        acc += (int64_t)b[(r * 7) & mask] + (int64_t)c[r & mask];
    }
    return acc;
}

__attribute__((noinline))
static int64_t run_strlen_bench(char *s64, char *s4k) {
    int64_t acc = 0;
    for (int64_t r = 0; r < 500000; r++) {
        s64[0] = (char)(65 + (r & 15));
        acc += (int64_t)strlen(s64);
    }
    for (int64_t r = 0; r < 50000; r++) {
        s4k[0] = (char)(65 + (r & 15));
        acc += (int64_t)strlen(s4k);
    }
    return acc;
}

int main(void) {
    const int64_t max_sz = 1048576;
    uint8_t *a = malloc((size_t)max_sz);
    uint8_t *b = malloc((size_t)max_sz);
    uint8_t *c = malloc((size_t)max_sz);
    char *s64 = malloc(64);
    char *s4k = malloc(4096);

    for (int64_t i = 0; i < max_sz; i++) a[i] = (uint8_t)(65 + ((i * 17 + 5) % 26));
    for (int64_t i = 0; i < 63; i++) s64[i] = (char)(65 + (i % 26));
    s64[63] = 0;
    for (int64_t i = 0; i < 4095; i++) s4k[i] = (char)(65 + (i % 26));
    s4k[4095] = 0;

    int64_t t0 = now_ns();
    int64_t chk = 0;
    chk += run_bulk_round(a, b, c, 64, 200000);
    chk += run_bulk_round(a, b, c, 4096, 16000);
    chk += run_bulk_round(a, b, c, 65536, 1200);
    chk += run_bulk_round(a, b, c, 1048576, 100);
    chk += run_strlen_bench(s64, s4k);
    int64_t dt_ns = now_ns() - t0;

    printf("time_ms=%.3f checksum=%lld\n", (double)dt_ns / 1e6, (long long)chk);
    free(a); free(b); free(c); free(s64); free(s4k);
    return 0;
}
