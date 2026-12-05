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
static uint64_t run_realloc_churn(int64_t iters) {
    uint8_t *ring[32] = {0};
    int64_t sizes[32] = {0};
    uint8_t *pinned[16] = {0};
    int64_t pinned_sz[16] = {0};

    for (int64_t i = 0; i < 16; i++) {
        int64_t psz = 8192 + i * 4096;
        uint8_t *pp = malloc((size_t)psz);
        if (pp) {
            memset(pp, (int)(i & 255), (size_t)psz);
            pp[psz / 2] = (uint8_t)((i * 7 + 3) & 255);
            pp[psz - 1] = (uint8_t)((i * 13 + 5) & 255);
        }
        pinned[i] = pp;
        pinned_sz[i] = psz;
    }

    uint64_t state = 0x9E3779B97F4A7C15ULL;
    uint64_t acc = 0;

    for (int64_t it = 0; it < iters; it++) {
        state = state * 6364136223846793005ULL + 1442695040888963407ULL;
        int64_t slot = (int64_t)((state >> 32) & 31ULL);
        if (ring[slot]) {
            uint8_t *old = ring[slot];
            int64_t osz = sizes[slot];
            acc += (uint64_t)old[0] + ((uint64_t)old[osz / 2] << 8) + ((uint64_t)old[osz - 1] << 16);
            free(old);
            ring[slot] = NULL;
            sizes[slot] = 0;
        }

        int64_t sz = 2048 + (int64_t)((state >> 20) & 3ULL) * 2048;
        uint8_t *p = malloc((size_t)sz);
        if (!p) break;
        memset(p, (int)(it & 255), (size_t)sz);
        p[sz / 2] = (uint8_t)((it * 5 + 1) & 255);
        p[sz - 1] = (uint8_t)((it * 11 + 7) & 255);

        int64_t steps = 2 + (int64_t)((state >> 40) & 3ULL);
        for (int64_t s = 0; s < steps; s++) {
            int64_t new_sz = sz * 2;
            uint8_t *np = realloc(p, (size_t)new_sz);
            if (!np) break;
            p = np;
            acc += (uint64_t)p[0] ^ (uint64_t)p[sz - 1];
            memset(p + sz, (int)((it + s * 17) & 255), (size_t)(new_sz - sz));
            sz = new_sz;
        }

        if ((it & 3) == 0 && sz >= 16384) {
            int64_t shrink_sz = sz / 2;
            uint8_t *sp = realloc(p, (size_t)shrink_sz);
            if (sp) {
                p = sp;
                sz = shrink_sz;
                acc += (uint64_t)p[0] + (uint64_t)p[sz - 1];
            }
        }

        ring[slot] = p;
        sizes[slot] = sz;
    }

    for (int64_t i = 0; i < 32; i++) {
        if (ring[i]) {
            int64_t osz = sizes[i];
            acc += (uint64_t)ring[i][0] + (uint64_t)ring[i][osz - 1];
            free(ring[i]);
        }
    }
    for (int64_t i = 0; i < 16; i++) {
        if (pinned[i]) {
            int64_t psz = pinned_sz[i];
            acc += (uint64_t)pinned[i][0] + (uint64_t)pinned[i][psz / 2] + (uint64_t)pinned[i][psz - 1];
            free(pinned[i]);
        }
    }
    return acc;
}

int main(void) {
    const int64_t iters = 4000;
    int64_t t0 = now_ns();
    uint64_t digest = run_realloc_churn(iters);
    int64_t dt_ns = now_ns() - t0;

    int64_t chk = (int64_t)(digest & 0x7FFFFFFFFFFFFFFFULL);
    printf("time_ms=%.3f checksum=%lld\n", (double)dt_ns / 1e6, (long long)chk);
    return 0;
}
