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

#define FFT_N 262144
#define FFT_LOG_N 18
#define FFT_HALF_N 131072
#define FFT_PI 3.14159265358979323846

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
static void fft_radix2(
    double *re,
    double *im,
    const int32_t *rev,
    const double *cos_tbl,
    const double *sin_tbl,
    int64_t n,
    int64_t inverse
) {
    for (int64_t i = 0; i < n; i++) {
        int64_t j = (int64_t)rev[i];
        if (i < j) {
            double tr = re[i];
            re[i] = re[j];
            re[j] = tr;
            double ti = im[i];
            im[i] = im[j];
            im[j] = ti;
        }
    }

    double sign = (inverse != 0) ? 1.0 : -1.0;
    for (int64_t len = 2; len <= n; len <<= 1) {
        int64_t half = len >> 1;
        int64_t step = n / len;
        for (int64_t i = 0; i < n; i += len) {
            for (int64_t k = 0; k < half; k++) {
                int64_t idx1 = i + k;
                int64_t idx2 = idx1 + half;
                int64_t tw = k * step;
                double wr = cos_tbl[tw];
                double wi = sign * sin_tbl[tw];
                double xr = re[idx2];
                double xi = im[idx2];
                double tr = wr * xr - wi * xi;
                double ti = wr * xi + wi * xr;
                double ur = re[idx1];
                double ui = im[idx1];
                re[idx1] = ur + tr;
                im[idx1] = ui + ti;
                re[idx2] = ur - tr;
                im[idx2] = ui - ti;
            }
        }
    }

    if (inverse != 0) {
        double inv_n = 1.0 / (double)n;
        for (int64_t i = 0; i < n; i++) {
            re[i] = re[i] * inv_n;
            im[i] = im[i] * inv_n;
        }
    }
}

int main(void) {
    const int64_t n = FFT_N;
    const int64_t half_n = FFT_HALF_N;

    double *re = (double *)malloc((size_t)n * sizeof(double));
    double *im = (double *)malloc((size_t)n * sizeof(double));
    int32_t *rev = (int32_t *)malloc((size_t)n * sizeof(int32_t));
    double *cos_tbl = (double *)malloc((size_t)half_n * sizeof(double));
    double *sin_tbl = (double *)malloc((size_t)half_n * sizeof(double));
    if (!re || !im || !rev || !cos_tbl || !sin_tbl) {
        free(re);
        free(im);
        free(rev);
        free(cos_tbl);
        free(sin_tbl);
        return 1;
    }

    uint64_t rng = 0x123456789ABCDEF1ULL;
    for (int64_t i = 0; i < n; i++) {
        re[i] = u64_to_unit_f64(splitmix64(&rng));
        im[i] = u64_to_unit_f64(splitmix64(&rng));
    }

    rev[0] = 0;
    for (int64_t i = 1; i < n; i++) {
        rev[i] = (rev[i >> 1] >> 1) | (int32_t)((i & 1) << (FFT_LOG_N - 1));
    }

    double two_pi_over_n = (2.0 * FFT_PI) / (double)n;
    for (int64_t k = 0; k < half_n; k++) {
        double angle = (double)k * two_pi_over_n;
        cos_tbl[k] = cos(angle);
        sin_tbl[k] = sin(angle);
    }

    int64_t t0 = now_ns();
    for (int r = 0; r < 3; r++) {
        fft_radix2(re, im, rev, cos_tbl, sin_tbl, n, 0);
        fft_radix2(re, im, rev, cos_tbl, sin_tbl, n, 1);
    }
    fft_radix2(re, im, rev, cos_tbl, sin_tbl, n, 0);
    int64_t dt_ns = now_ns() - t0;

    double sampled = 0.0;
    for (int64_t k = 0; k < n; k += 257) {
        sampled += fabs(re[k]) + fabs(im[k]);
    }
    double total_energy = 0.0;
    for (int64_t i = 0; i < n; i++) {
        total_energy += re[i] * re[i] + im[i] * im[i];
    }
    int64_t chk_i = (int64_t)((sampled + total_energy * 1.0e-6) * 100.0);

    printf("time_ms=%.3f checksum=%lld\n", (double)dt_ns / 1e6, (long long)chk_i);

    free(re);
    free(im);
    free(rev);
    free(cos_tbl);
    free(sin_tbl);
    return 0;
}
