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
static int64_t run_sieve(uint8_t *flags, int64_t limit) {
    for (int64_t i = 0; i <= limit; i++) flags[i] = 1;
    flags[0] = 0;
    flags[1] = 0;
    for (int64_t p = 2; p * p <= limit; p++) {
        if (flags[p]) {
            for (int64_t m = p * p; m <= limit; m += p) flags[m] = 0;
        }
    }
    int64_t cnt = 0;
    for (int64_t i = 2; i <= limit; i++) {
        if (flags[i]) cnt++;
    }
    return cnt;
}

static void qsort_rec(int64_t *arr, int64_t lo, int64_t hi) {
    int64_t l = lo, r = hi;
    while (l < r) {
        int64_t pivot = arr[(l + r) >> 1];
        int64_t i = l, j = r;
        while (i <= j) {
            while (arr[i] < pivot) i++;
            while (arr[j] > pivot) j--;
            if (i <= j) {
                int64_t tmp = arr[i];
                arr[i] = arr[j];
                arr[j] = tmp;
                i++;
                j--;
            }
        }
        if ((j - l) < (r - i)) {
            if (l < j) qsort_rec(arr, l, j);
            l = i;
        } else {
            if (i < r) qsort_rec(arr, i, r);
            r = j;
        }
    }
}

int main(void) {
    const int64_t sieve_n = 2000000;
    const int64_t sort_n = 200000;
    uint8_t *flags = malloc((size_t)(sieve_n + 16));
    int64_t *arr = malloc((size_t)(sort_n * 8));

    uint64_t st = 0x123456789ABCDEF0ULL;
    for (int64_t i = 0; i < sort_n; i++) {
        st ^= st << 13;
        st ^= st >> 7;
        st ^= st << 17;
        arr[i] = (int64_t)(st & 0x7FFFFFFFULL);
    }

    int64_t t0 = now_ns();
    int64_t primes = run_sieve(flags, sieve_n);
    qsort_rec(arr, 0, sort_n - 1);
    int64_t dt_ns = now_ns() - t0;

    int64_t chk = primes + arr[0] + arr[sort_n / 2] + arr[sort_n - 1];
    printf("time_ms=%.3f primes=%lld checksum=%lld\n",
           (double)dt_ns / 1e6, (long long)primes, (long long)chk);
    free(flags);
    free(arr);
    return 0;
}
