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
#include <immintrin.h>

static int64_t now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (int64_t)ts.tv_sec * 1000000000LL + (int64_t)ts.tv_nsec;
}

__attribute__((noinline))
static double run_simd_f32x8(float *buf_x, const float *buf_v, int64_t n, int64_t reps) {
    __m256 dt8 = _mm256_set1_ps(0.015625f);
    for (int64_t rep = 0; rep < reps; rep++) {
        for (int64_t j = 0; j < n; j += 8) {
            __m256 px = _mm256_loadu_ps(&buf_x[j]);
            __m256 vx = _mm256_loadu_ps(&buf_v[j]);
            _mm256_storeu_ps(&buf_x[j], _mm256_fmadd_ps(vx, dt8, px));
        }
    }
    double sum = 0.0;
    for (int64_t i = 0; i < n; i++) sum += (double)buf_x[i];
    return sum;
}

int main(void) {
    const int64_t n = 4096;
    const int64_t reps = 200000;
    float *bx = aligned_alloc(32, (size_t)(n * 4));
    float *bv = aligned_alloc(32, (size_t)(n * 4));
    for (int64_t i = 0; i < n; i++) {
        bx[i] = (float)(i & 255) * 0.25f;
        bv[i] = 1.25f;
    }
    int64_t t0 = now_ns();
    double chk = run_simd_f32x8(bx, bv, n, reps);
    int64_t dt_ns = now_ns() - t0;
    int64_t chk_i = (int64_t)(chk * 100.0);
    printf("time_ms=%.3f checksum=%lld\n", (double)dt_ns / 1e6, (long long)chk_i);
    free(bx);
    free(bv);
    return 0;
}
