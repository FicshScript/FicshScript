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
static int64_t lz77_compress(const uint8_t *src, int64_t n, uint8_t *dst, int32_t *head) {
    for (int64_t i = 0; i < 4096; i++) head[i] = -1;
    int64_t pos = 0;
    int64_t out_pos = 0;
    while (pos < n) {
        int64_t flag_pos = out_pos++;
        uint32_t flags = 0;
        for (int64_t bit = 0; bit < 8 && pos < n; bit++) {
            int matched = 0;
            if (pos + 3 <= n) {
                uint32_t b0 = src[pos];
                uint32_t b1 = src[pos + 1];
                uint32_t b2 = src[pos + 2];
                uint32_t h = ((b0 << 10) ^ (b1 << 5) ^ b2) & 4095U;
                int64_t cand = (int64_t)head[h];
                head[h] = (int32_t)pos;
                if (cand >= 0) {
                    int64_t dist = pos - cand;
                    if (dist >= 1 && dist <= 4096) {
                        int64_t max_len = n - pos;
                        if (max_len > 18) max_len = 18;
                        int64_t mlen = 0;
                        while (mlen < max_len && src[cand + mlen] == src[pos + mlen]) {
                            mlen++;
                        }
                        if (mlen >= 3) {
                            uint32_t tok = (uint32_t)(((dist - 1) << 4) | (mlen - 3));
                            dst[out_pos] = (uint8_t)(tok & 255U);
                            dst[out_pos + 1] = (uint8_t)((tok >> 8) & 255U);
                            out_pos += 2;
                            flags |= (1U << (uint32_t)bit);
                            pos += mlen;
                            matched = 1;
                        }
                    }
                }
            }
            if (!matched) {
                dst[out_pos++] = src[pos++];
            }
        }
        dst[flag_pos] = (uint8_t)flags;
    }
    return out_pos;
}

__attribute__((noinline))
static void lz77_decompress(const uint8_t *comp, uint8_t *out, int64_t n) {
    int64_t ip = 0;
    int64_t op = 0;
    while (op < n) {
        uint32_t flags = comp[ip++];
        for (int64_t bit = 0; bit < 8 && op < n; bit++) {
            if ((flags & (1U << (uint32_t)bit)) == 0) {
                out[op++] = comp[ip++];
            } else {
                int64_t tok = (int64_t)comp[ip] | ((int64_t)comp[ip + 1] << 8);
                ip += 2;
                int64_t dist = (tok >> 4) + 1;
                int64_t mlen = (tok & 15) + 3;
                int64_t base = op - dist;
                for (int64_t k = 0; k < mlen; k++) {
                    out[op + k] = out[base + k];
                }
                op += mlen;
            }
        }
    }
}

static uint64_t fnv1a(const uint8_t *p, int64_t len) {
    uint64_t h = 0xcbf29ce484222325ULL;
    const uint64_t prime = 0x00000100000001b3ULL;
    for (int64_t i = 0; i < len; i++) {
        h = (h ^ (uint64_t)p[i]) * prime;
    }
    return h;
}

int main(void) {
    const int64_t n = 4194304;
    const int64_t dst_cap = n + (n / 4) + 256;
    uint8_t *src = malloc((size_t)n);
    uint8_t *comp = malloc((size_t)dst_cap);
    uint8_t *out = malloc((size_t)n);
    int32_t *head = malloc(4096 * sizeof(int32_t));

    uint8_t dict[256];
    uint64_t st = 0x9E3779B97F4A7C15ULL;
    for (int i = 0; i < 256; i++) {
        st ^= st << 13; st ^= st >> 7; st ^= st << 17;
        dict[i] = (uint8_t)(32 + (st & 63ULL));
    }
    int64_t p = 0;
    while (p < n) {
        st ^= st << 13; st ^= st >> 7; st ^= st << 17;
        if (st & 3ULL) {
            int slot = (int)((st >> 4) & 15ULL) * 16;
            for (int k = 0; k < 16 && p < n; k++) src[p++] = dict[slot + k];
        } else {
            for (int k = 0; k < 16 && p < n; k++) {
                st ^= st << 13; st ^= st >> 7; st ^= st << 17;
                src[p++] = (uint8_t)(65 + (st % 26ULL));
            }
        }
    }

    int64_t t0 = now_ns();
    int64_t comp_len = 0;
    for (int rep = 0; rep < 2; rep++) {
        comp_len = lz77_compress(src, n, comp, head);
        lz77_decompress(comp, out, n);
    }
    int64_t dt_ns = now_ns() - t0;

    uint64_t h = fnv1a(out, n);
    int64_t chk = (int64_t)((h ^ (uint64_t)comp_len) & 0x7FFFFFFFFFFFFFFFULL);
    printf("time_ms=%.3f comp_bytes=%lld checksum=%lld\n",
           (double)dt_ns / 1e6, (long long)comp_len, (long long)chk);
    free(src); free(comp); free(out); free(head);
    return 0;
}
