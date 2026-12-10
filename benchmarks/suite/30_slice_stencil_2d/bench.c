// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

enum {
    IMG_W = 1024,
    IMG_H = 1024,
    IMG_CNT = 1024 * 1024,
    STENCIL_ITERS = 20
};

static inline int64_t now_ns(void) {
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

__attribute__((noinline))
static void stencil_step(const float * restrict src, float * restrict dst, int64_t w, int64_t h) {
    for (int64_t r = 1; r < h - 1; r++) {
        const float * restrict prev_row = src + (r - 1) * w;
        const float * restrict cur_row  = src + r * w;
        const float * restrict next_row = src + (r + 1) * w;
        float * restrict out_row        = dst + r * w;
        for (int64_t c = 1; c < w - 1; c++) {
            out_row[c] = (cur_row[c] + prev_row[c] + next_row[c] + cur_row[c - 1] + cur_row[c + 1]) * 0.2f;
        }
    }
}

int main(void) {
    size_t bytes = (size_t)IMG_CNT * sizeof(float);
    float *buf_a = (float *)aligned_alloc(64, bytes);
    float *buf_b = (float *)aligned_alloc(64, bytes);
    if (!buf_a || !buf_b) {
        free(buf_a);
        free(buf_b);
        return 1;
    }

    uint64_t rng = 0x123456789ABCDEF0ULL;
    for (int64_t i = 0; i < IMG_CNT; i++) {
        uint64_t x = splitmix64(&rng);
        int64_t v = (int64_t)(x & 1023ULL) - 512;
        buf_a[i] = (float)v * 0.0625f;
    }
    memcpy(buf_b, buf_a, bytes);

    int64_t t0 = now_ns();
    for (int64_t it = 0; it < STENCIL_ITERS; it++) {
        if ((it & 1) == 0) {
            stencil_step(buf_a, buf_b, IMG_W, IMG_H);
        } else {
            stencil_step(buf_b, buf_a, IMG_W, IMG_H);
        }
    }
    int64_t dt_ns = now_ns() - t0;

    double sum = 0.0;
    for (int64_t r = 16; r < IMG_H - 1; r += 16) {
        for (int64_t c = 16; c < IMG_W - 1; c += 16) {
            double av = fabs((double)buf_a[r * IMG_W + c]);
            double wt = (double)(((r * 7 + c * 13) & 15) + 1) * 0.0625;
            sum += av * wt;
        }
    }
    int64_t chk_i = (int64_t)(sum * 100.0);

    free(buf_a);
    free(buf_b);

    printf("time_ms=%.3f checksum=%lld\n", (double)dt_ns / 1e6, (long long)chk_i);
    return 0;
}
