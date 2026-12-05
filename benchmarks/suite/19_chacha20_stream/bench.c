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

static inline uint32_t rotl32(uint32_t v, uint32_t n) {
    return (v << n) | (v >> (32U - n));
}

static inline void xor_u32_le(uint8_t *dst, int64_t off, uint32_t v) {
    dst[off]     ^= (uint8_t)(v & 0xFFU);
    dst[off + 1] ^= (uint8_t)((v >> 8) & 0xFFU);
    dst[off + 2] ^= (uint8_t)((v >> 16) & 0xFFU);
    dst[off + 3] ^= (uint8_t)((v >> 24) & 0xFFU);
}

__attribute__((noinline))
static void chacha20_xor(uint8_t *buf, int64_t blocks, int64_t reps, const uint32_t *key, const uint32_t *nonce) {
    const uint32_t c0 = 0x61707865U, c1 = 0x3320646eU, c2 = 0x79622d32U, c3 = 0x6b206574U;
    const uint32_t k0 = key[0], k1 = key[1], k2 = key[2], k3 = key[3];
    const uint32_t k4 = key[4], k5 = key[5], k6 = key[6], k7 = key[7];
    const uint32_t n0 = nonce[0], n1 = nonce[1], n2 = nonce[2];

    uint32_t counter = 1U;
    for (int64_t r = 0; r < reps; r++) {
        for (int64_t blk = 0; blk < blocks; blk++) {
            uint32_t x0 = c0, x1 = c1, x2 = c2, x3 = c3;
            uint32_t x4 = k0, x5 = k1, x6 = k2, x7 = k3;
            uint32_t x8 = k4, x9 = k5, x10 = k6, x11 = k7;
            uint32_t x12 = counter, x13 = n0, x14 = n1, x15 = n2;

            for (int64_t rnd = 0; rnd < 10; rnd++) {
                x0 += x4; x12 = rotl32(x12 ^ x0, 16);
                x8 += x12; x4 = rotl32(x4 ^ x8, 12);
                x0 += x4; x12 = rotl32(x12 ^ x0, 8);
                x8 += x12; x4 = rotl32(x4 ^ x8, 7);

                x1 += x5; x13 = rotl32(x13 ^ x1, 16);
                x9 += x13; x5 = rotl32(x5 ^ x9, 12);
                x1 += x5; x13 = rotl32(x13 ^ x1, 8);
                x9 += x13; x5 = rotl32(x5 ^ x9, 7);

                x2 += x6; x14 = rotl32(x14 ^ x2, 16);
                x10 += x14; x6 = rotl32(x6 ^ x10, 12);
                x2 += x6; x14 = rotl32(x14 ^ x2, 8);
                x10 += x14; x6 = rotl32(x6 ^ x10, 7);

                x3 += x7; x15 = rotl32(x15 ^ x3, 16);
                x11 += x15; x7 = rotl32(x7 ^ x11, 12);
                x3 += x7; x15 = rotl32(x15 ^ x3, 8);
                x11 += x15; x7 = rotl32(x7 ^ x11, 7);

                x0 += x5; x15 = rotl32(x15 ^ x0, 16);
                x10 += x15; x5 = rotl32(x5 ^ x10, 12);
                x0 += x5; x15 = rotl32(x15 ^ x0, 8);
                x10 += x15; x5 = rotl32(x5 ^ x10, 7);

                x1 += x6; x12 = rotl32(x12 ^ x1, 16);
                x11 += x12; x6 = rotl32(x6 ^ x11, 12);
                x1 += x6; x12 = rotl32(x12 ^ x1, 8);
                x11 += x12; x6 = rotl32(x6 ^ x11, 7);

                x2 += x7; x13 = rotl32(x13 ^ x2, 16);
                x8 += x13; x7 = rotl32(x7 ^ x8, 12);
                x2 += x7; x13 = rotl32(x13 ^ x2, 8);
                x8 += x13; x7 = rotl32(x7 ^ x8, 7);

                x3 += x4; x14 = rotl32(x14 ^ x3, 16);
                x9 += x14; x4 = rotl32(x4 ^ x9, 12);
                x3 += x4; x14 = rotl32(x14 ^ x3, 8);
                x9 += x14; x4 = rotl32(x4 ^ x9, 7);
            }

            int64_t off = blk * 64;
            xor_u32_le(buf, off,      x0 + c0);
            xor_u32_le(buf, off + 4,  x1 + c1);
            xor_u32_le(buf, off + 8,  x2 + c2);
            xor_u32_le(buf, off + 12, x3 + c3);
            xor_u32_le(buf, off + 16, x4 + k0);
            xor_u32_le(buf, off + 20, x5 + k1);
            xor_u32_le(buf, off + 24, x6 + k2);
            xor_u32_le(buf, off + 28, x7 + k3);
            xor_u32_le(buf, off + 32, x8 + k4);
            xor_u32_le(buf, off + 36, x9 + k5);
            xor_u32_le(buf, off + 40, x10 + k6);
            xor_u32_le(buf, off + 44, x11 + k7);
            xor_u32_le(buf, off + 48, x12 + counter);
            xor_u32_le(buf, off + 52, x13 + n0);
            xor_u32_le(buf, off + 56, x14 + n1);
            xor_u32_le(buf, off + 60, x15 + n2);

            counter += 1U;
        }
    }
}

static uint64_t fnv1a(const uint8_t *p, int64_t len) {
    uint64_t h = 0xcbf29ce484222325ULL;
    for (int64_t i = 0; i < len; i++) {
        h ^= (uint64_t)p[i];
        h *= 0x00000100000001b3ULL;
    }
    return h;
}

int main(void) {
    const int64_t blocks = 1024;
    const int64_t len = blocks * 64;
    const int64_t reps = 1024;
    uint8_t *buf = malloc((size_t)len);
    if (!buf) return 1;

    for (int64_t i = 0; i < len; i++) buf[i] = (uint8_t)((i * 37 + 13) & 255);

    uint32_t key[8];
    for (int i = 0; i < 8; i++) key[i] = 0x03020100U + (uint32_t)i * 0x04040404U;
    uint32_t nonce[3] = {0x09000000U, 0x4a000000U, 0x00000000U};

    int64_t t0 = now_ns();
    chacha20_xor(buf, blocks, reps, key, nonce);
    int64_t dt_ns = now_ns() - t0;

    uint64_t digest = fnv1a(buf, len);
    int64_t chk = (int64_t)(digest & 0x7FFFFFFFFFFFFFFFULL);
    printf("time_ms=%.3f checksum=%lld\n", (double)dt_ns / 1e6, (long long)chk);
    free(buf);
    return 0;
}
