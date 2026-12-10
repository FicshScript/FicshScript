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

static int64_t now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (int64_t)ts.tv_sec * 1000000000LL + (int64_t)ts.tv_nsec;
}

static uint64_t splitmix64(uint64_t *state) {
    *state += 0x9E3779B97F4A7C15ULL;
    uint64_t z = *state;
    z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9ULL;
    z = (z ^ (z >> 27)) * 0x94D049BB133111EBULL;
    return z ^ (z >> 31);
}

__attribute__((noinline))
static void cholesky_solve(const double * restrict a, double * restrict l,
                           const double * restrict b, double * restrict y,
                           double * restrict x, int64_t n) {
    memcpy(l, a, (size_t)(n * n) * sizeof(double));

    for (int64_t i = 0; i < n; i++) {
        int64_t row_i = i * n;
        for (int64_t j = 0; j < i; j++) {
            int64_t row_j = j * n;
            double sum = 0.0;
            for (int64_t k = 0; k < j; k++) {
                sum += l[row_i + k] * l[row_j + k];
            }
            l[row_i + j] = (l[row_i + j] - sum) / l[row_j + j];
        }
        double dsum = 0.0;
        for (int64_t k = 0; k < i; k++) {
            double v = l[row_i + k];
            dsum += v * v;
        }
        l[row_i + i] = sqrt(l[row_i + i] - dsum);
    }

    for (int64_t i = 0; i < n; i++) {
        int64_t row_i = i * n;
        double sum = b[i];
        for (int64_t j = 0; j < i; j++) {
            sum -= l[row_i + j] * y[j];
        }
        y[i] = sum / l[row_i + i];
    }

    for (int64_t i = n - 1; i >= 0; i--) {
        double sum = y[i];
        for (int64_t j = i + 1; j < n; j++) {
            sum -= l[j * n + i] * x[j];
        }
        x[i] = sum / l[i * n + i];
    }
}

int main(void) {
    const int64_t n = 1024;
    const int64_t iters = 2;
    size_t mat_bytes = (size_t)(n * n) * sizeof(double);
    size_t vec_bytes = (size_t)n * sizeof(double);

    double *a = aligned_alloc(64, mat_bytes);
    double *l = aligned_alloc(64, mat_bytes);
    double *b = aligned_alloc(64, vec_bytes);
    double *y = aligned_alloc(64, vec_bytes);
    double *x = aligned_alloc(64, vec_bytes);
    if (!a || !l || !b || !y || !x) {
        free(a); free(l); free(b); free(y); free(x);
        return 1;
    }

    for (int64_t i = 0; i < n; i++) {
        for (int64_t j = 0; j < n; j++) {
            int64_t min_ij = i < j ? i : j;
            int64_t max_ij = i > j ? i : j;
            int64_t diff = max_ij - min_ij;
            double pert = (double)(((min_ij * 13 + max_ij * 7) & 31) - 16);
            double val = 1.0 / (1.0 + (double)diff) + 0.001 * pert * 0.01;
            if (i == j) {
                val += 16.0;
            }
            a[i * n + j] = val;
        }
    }

    uint64_t rng = 0x123456789ABCDEF0ULL;
    for (int64_t i = 0; i < n; i++) {
        uint64_t r = splitmix64(&rng);
        int64_t signed_v = (int64_t)(r & 0xFFFFULL) - 32768;
        b[i] = (double)signed_v * 0.001;
        y[i] = 0.0;
        x[i] = 0.0;
    }

    int64_t t0 = now_ns();
    for (int64_t iter = 0; iter < iters; iter++) {
        cholesky_solve(a, l, b, y, x, n);
    }
    int64_t dt_ns = now_ns() - t0;

    double chk = 0.0;
    for (int64_t i = 0; i < n; i++) {
        double w = 1.0 + (double)(i & 15) * 0.1;
        chk += fabs(x[i]) * w;
    }
    int64_t chk_i = (int64_t)(chk * 10000.0);

    printf("time_ms=%.3f checksum=%lld\n", (double)dt_ns / 1e6, (long long)chk_i);
    free(a);
    free(l);
    free(b);
    free(y);
    free(x);
    return 0;
}
