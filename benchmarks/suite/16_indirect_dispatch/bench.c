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

typedef uint64_t (*op_fn)(uint64_t, uint64_t);

__attribute__((noinline)) static uint64_t op0(uint64_t a, uint64_t b)  { return a + b + 1ULL; }
__attribute__((noinline)) static uint64_t op1(uint64_t a, uint64_t b)  { return a ^ (b * 3ULL); }
__attribute__((noinline)) static uint64_t op2(uint64_t a, uint64_t b)  { return (a << 1) ^ (b >> 1); }
__attribute__((noinline)) static uint64_t op3(uint64_t a, uint64_t b)  { return a - b + 7ULL; }
__attribute__((noinline)) static uint64_t op4(uint64_t a, uint64_t b)  { return (a * 13ULL) ^ b; }
__attribute__((noinline)) static uint64_t op5(uint64_t a, uint64_t b)  { return (a >> 3) + (b << 2); }
__attribute__((noinline)) static uint64_t op6(uint64_t a, uint64_t b)  { return (a + 17ULL) ^ (b + 5ULL); }
__attribute__((noinline)) static uint64_t op7(uint64_t a, uint64_t b)  { return (a ^ 0x5A5AULL) + b; }
__attribute__((noinline)) static uint64_t op8(uint64_t a, uint64_t b)  { return (a + b) * 3ULL; }
__attribute__((noinline)) static uint64_t op9(uint64_t a, uint64_t b)  { return (a ^ (a >> 7)) + b; }
__attribute__((noinline)) static uint64_t op10(uint64_t a, uint64_t b) { return (a - (b & 255ULL)) ^ 11ULL; }
__attribute__((noinline)) static uint64_t op11(uint64_t a, uint64_t b) { return (a + (b << 3)) ^ (a >> 5); }
__attribute__((noinline)) static uint64_t op12(uint64_t a, uint64_t b) { return (a ^ b) + 31ULL; }
__attribute__((noinline)) static uint64_t op13(uint64_t a, uint64_t b) { return (a * 7ULL) - b; }
__attribute__((noinline)) static uint64_t op14(uint64_t a, uint64_t b) { return (a >> 2) ^ (b * 5ULL); }
__attribute__((noinline)) static uint64_t op15(uint64_t a, uint64_t b) { return a + (b ^ 19ULL); }

__attribute__((noinline))
static uint64_t run_dispatch(op_fn *tbl, const uint8_t *ops, int64_t n, int64_t reps) {
    uint64_t acc = 0x123456789ABCDEF0ULL;
    for (int64_t r = 0; r < reps; r++) {
        for (int64_t i = 0; i < n; i++) {
            acc = tbl[ops[i]](acc, (uint64_t)(i + r));
        }
    }
    return acc;
}

int main(void) {
    op_fn tbl[16] = {
        op0, op1, op2, op3, op4, op5, op6, op7,
        op8, op9, op10, op11, op12, op13, op14, op15
    };
    const int64_t n = 65536;
    uint8_t *ops = malloc((size_t)n);

    uint64_t st = 0x9E3779B97F4A7C15ULL;
    for (int64_t i = 0; i < n; i++) {
        st ^= st << 13; st ^= st >> 7; st ^= st << 17;
        ops[i] = (uint8_t)((st >> 12) & 15ULL);
    }

    int64_t t0 = now_ns();
    uint64_t res = run_dispatch(tbl, ops, n, 300);
    int64_t dt_ns = now_ns() - t0;

    int64_t chk = (int64_t)(res & 0x7FFFFFFFFFFFFFFFULL);
    printf("time_ms=%.3f checksum=%lld\n", (double)dt_ns / 1e6, (long long)chk);
    free(ops);
    return 0;
}
