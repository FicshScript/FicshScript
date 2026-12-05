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
static uint64_t run_hashes(const uint8_t *buf, int64_t len, int64_t reps, const uint32_t *crc_tbl) {
    uint64_t acc = 0;
    for (int64_t r = 0; r < reps; r++) {
        uint64_t h = 0xcbf29ce484222325ULL;
        const uint64_t prime = 0x00000100000001b3ULL;
        uint32_t crc = 0xFFFFFFFFU;
        for (int64_t i = 0; i < len; i++) {
            uint8_t b = buf[i];
            h = (h ^ (uint64_t)b) * prime;
            int64_t idx = (int64_t)((crc ^ (uint32_t)b) & 0xFFU);
            crc = (crc >> 8) ^ crc_tbl[idx];
        }
        acc ^= h ^ (uint64_t)(crc ^ 0xFFFFFFFFU);
    }
    return acc;
}

int main(void) {
    const int64_t len = 65536;
    const int64_t reps = 2001;
    uint8_t *buf = malloc((size_t)len);
    uint32_t *tbl = malloc(256 * sizeof(uint32_t));

    for (int64_t i = 0; i < len; i++) buf[i] = (uint8_t)((i * 31 + 17) & 255);
    for (int64_t i = 0; i < 256; i++) {
        uint32_t c = (uint32_t)i;
        for (int b = 0; b < 8; b++) {
            c = (c & 1U) ? ((c >> 1) ^ 0xEDB88320U) : (c >> 1);
        }
        tbl[i] = c;
    }

    int64_t t0 = now_ns();
    uint64_t digest = run_hashes(buf, len, reps, tbl);
    int64_t dt_ns = now_ns() - t0;

    int64_t chk = (int64_t)(digest & 0x7FFFFFFFFFFFFFFFULL);
    printf("time_ms=%.3f checksum=%lld\n", (double)dt_ns / 1e6, (long long)chk);
    free(buf);
    free(tbl);
    return 0;
}
