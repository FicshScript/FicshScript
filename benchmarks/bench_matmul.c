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
static void matmul_ikj(const float *a, const float *b, float *c, int64_t n) {
    for (int64_t i = 0; i < n; i++) {
        float *c_row = c + i * n;
        const float *a_row = a + i * n;
        for (int64_t k = 0; k < n; k++) {
            float aik = a_row[k];
            const float *b_row = b + k * n;
            for (int64_t j = 0; j < n; j++) {
                c_row[j] = c_row[j] + aik * b_row[j];
            }
        }
    }
}

int main(void) {
    const int64_t n = 512;
    size_t bytes = (size_t)(n * n * 4);
    float *a = aligned_alloc(64, bytes);
    float *b = aligned_alloc(64, bytes);
    float *c = aligned_alloc(64, bytes);

    for (int64_t i = 0; i < n * n; i++) {
        a[i] = (float)((i * 17 + 3) & 31) * 0.03125f;
        b[i] = (float)((i * 13 + 7) & 31) * 0.03125f;
        c[i] = 0.0f;
    }

    int64_t t0 = now_ns();
    matmul_ikj(a, b, c, n);
    int64_t dt_ns = now_ns() - t0;

    double chk = (double)c[0] + (double)c[n * n / 2] + (double)c[n * n - 1];
    printf("time_ms=%.3f checksum=%.3f\n", (double)dt_ns / 1e6, chk);
    free(a);
    free(b);
    free(c);
    return 0;
}
