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
#include <time.h>

#define SPMV_ROWS 131072
#define SPMV_DEG 16
#define SPMV_NNZ (SPMV_ROWS * SPMV_DEG)
#define SPMV_ITERS 25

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

static inline double u64_to_unit_f64(uint64_t z) {
    return (double)(int64_t)(z >> 11) * (1.0 / 4503599627370496.0) - 1.0;
}

__attribute__((noinline))
static void spmv_csr(
    int64_t n_rows,
    const int32_t *row_ptr,
    const int32_t *col_idx,
    const double *vals,
    const double *x,
    double *y
) {
    for (int64_t r = 0; r < n_rows; r++) {
        int64_t start = (int64_t)row_ptr[r];
        int64_t end = (int64_t)row_ptr[r + 1];
        double sum = 0.0;
        for (int64_t k = start; k < end; k++) {
            sum += vals[k] * x[col_idx[k]];
        }
        y[r] = sum;
    }
}

int main(void) {
    const int64_t n_rows = SPMV_ROWS;
    const int64_t nnz = SPMV_NNZ;
    const int64_t mask = n_rows - 1;

    int32_t *row_ptr = (int32_t *)malloc((size_t)(n_rows + 1) * sizeof(int32_t));
    int32_t *col_idx = (int32_t *)malloc((size_t)nnz * sizeof(int32_t));
    double *vals = (double *)malloc((size_t)nnz * sizeof(double));
    double *x = (double *)malloc((size_t)n_rows * sizeof(double));
    double *y = (double *)malloc((size_t)n_rows * sizeof(double));
    if (!row_ptr || !col_idx || !vals || !x || !y) {
        free(row_ptr);
        free(col_idx);
        free(vals);
        free(x);
        free(y);
        return 1;
    }

    uint64_t rng = 0x243F6A8885A308D3ULL;
    for (int64_t r = 0; r < n_rows; r++) {
        int64_t base = r * SPMV_DEG;
        row_ptr[r] = (int32_t)base;
        for (int64_t j = 0; j < 8; j++) {
            int64_t col = (r + n_rows - 16 + j * 5) & mask;
            col_idx[base + j] = (int32_t)col;
            double v = u64_to_unit_f64(splitmix64(&rng));
            if (fabs(v) < 1.0e-6) v = 0.5;
            vals[base + j] = v;
        }
        for (int64_t j = 8; j < 16; j++) {
            int64_t col = (int64_t)(splitmix64(&rng) >> 16) & mask;
            col_idx[base + j] = (int32_t)col;
            double v = u64_to_unit_f64(splitmix64(&rng));
            if (fabs(v) < 1.0e-6) v = 0.5;
            vals[base + j] = v;
        }
    }
    row_ptr[n_rows] = (int32_t)nnz;

    for (int64_t i = 0; i < n_rows; i++) {
        x[i] = u64_to_unit_f64(splitmix64(&rng));
        y[i] = 0.0;
    }

    int64_t t0 = now_ns();
    for (int64_t iter = 0; iter < SPMV_ITERS; iter++) {
        spmv_csr(n_rows, row_ptr, col_idx, vals, x, y);
        for (int64_t i = 0; i < n_rows; i++) {
            x[i] = y[i] * 0.0625 + 0.001;
        }
    }
    int64_t dt_ns = now_ns() - t0;

    double chk = 0.0;
    for (int64_t i = 0; i < n_rows; i++) {
        chk += fabs(y[i]) * (1.0 + (double)(i & 7) * 0.1);
    }
    int64_t chk_i = (int64_t)(chk * 1000.0);

    printf("time_ms=%.3f checksum=%lld\n", (double)dt_ns / 1e6, (long long)chk_i);

    free(row_ptr);
    free(col_idx);
    free(vals);
    free(x);
    free(y);
    return 0;
}
