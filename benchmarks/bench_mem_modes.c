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

static int64_t now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (int64_t)ts.tv_sec * 1000000000LL + (int64_t)ts.tv_nsec;
}

__attribute__((noinline))
static int64_t bench_heap_churn(int64_t cycles) {
    int64_t acc = 0;
    for (int64_t i = 0; i < cycles; i++) {
        int64_t * volatile p = (int64_t *)malloc(128);
        p[0] = i;
        p[7] = i * 3 + 1;
        p[15] = p[0] + p[7];
        acc += p[15];
        free((void *)p);
    }
    return acc;
}

__attribute__((noinline))
static int64_t bench_vec_and_scan(int64_t n, int64_t reps) {
    int64_t cap = 16, len = 0;
    int64_t *data = (int64_t *)malloc((size_t)(cap * 8));
    for (int64_t i = 0; i < n; i++) {
        if (len >= cap) {
            cap *= 2;
            data = (int64_t *)realloc(data, (size_t)(cap * 8));
        }
        data[len++] = (i * 7 + 3) & 1023;
    }
    int64_t sum = 0;
    for (int64_t r = 0; r < reps; r++) {
        for (int64_t i = 0; i < n; i++) sum += data[i];
    }
    free(data);
    return sum;
}

int main(void) {
    int64_t t0 = now_ns();
    int64_t c1 = bench_heap_churn(20000);
    int64_t t1 = now_ns();
    int64_t c2 = bench_vec_and_scan(4096, 1000);
    int64_t t2 = now_ns();
    printf("churn_ms=%.3f scan_ms=%.3f total_ms=%.3f checksum=%lld\n",
           (double)(t1 - t0) / 1e6, (double)(t2 - t1) / 1e6,
           (double)(t2 - t0) / 1e6, (long long)(c1 + c2));
    return 0;
}
