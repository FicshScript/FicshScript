// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

static int64_t now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (int64_t)ts.tv_sec * 1000000000LL + (int64_t)ts.tv_nsec;
}

static inline uint64_t splitmix64(uint64_t *st) {
    *st += 0x9E3779B97F4A7C15ULL;
    uint64_t z = *st;
    z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9ULL;
    z = (z ^ (z >> 27)) * 0x94D049BB133111EBULL;
    return z ^ (z >> 31);
}

static inline int64_t encode_cp(uint8_t *buf, int64_t pos, uint32_t cp) {
    if (cp < 0x80U) {
        buf[pos] = (uint8_t)cp;
        return pos + 1;
    } else if (cp < 0x800U) {
        buf[pos] = (uint8_t)(0xC0U | (cp >> 6));
        buf[pos + 1] = (uint8_t)(0x80U | (cp & 0x3FU));
        return pos + 2;
    } else if (cp < 0x10000U) {
        buf[pos] = (uint8_t)(0xE0U | (cp >> 12));
        buf[pos + 1] = (uint8_t)(0x80U | ((cp >> 6) & 0x3FU));
        buf[pos + 2] = (uint8_t)(0x80U | (cp & 0x3FU));
        return pos + 3;
    } else {
        buf[pos] = (uint8_t)(0xF0U | (cp >> 18));
        buf[pos + 1] = (uint8_t)(0x80U | ((cp >> 12) & 0x3FU));
        buf[pos + 2] = (uint8_t)(0x80U | ((cp >> 6) & 0x3FU));
        buf[pos + 3] = (uint8_t)(0x80U | (cp & 0x3FU));
        return pos + 4;
    }
}

static int64_t generate_utf8_corpus(uint8_t *buf, int64_t target_bytes) {
    uint64_t st = 0x285554463850524FULL;
    int64_t pos = 0;
    int64_t limit = target_bytes - 4;
    while (pos < limit) {
        uint64_t r = splitmix64(&st);
        uint64_t cat = r % 100ULL;
        uint64_t r2 = r >> 8;
        uint32_t cp = 0x20U;
        if (cat < 45ULL) {
            uint64_t sub = r2 % 100ULL;
            uint64_t v = r2 >> 8;
            if (sub < 18ULL) {
                uint64_t s = sub % 8ULL;
                if (s < 3ULL) cp = 0x20U;
                else if (s == 3ULL) cp = 0x2CU;
                else if (s == 4ULL) cp = 0x2EU;
                else if (s == 5ULL) cp = 0x2DU;
                else if (s == 6ULL) cp = 0x3AU;
                else cp = 0x0AU;
            } else if (sub < 55ULL) {
                cp = 0x41U + (uint32_t)(v % 26ULL);
            } else if (sub < 88ULL) {
                cp = 0x61U + (uint32_t)(v % 26ULL);
            } else {
                cp = 0x30U + (uint32_t)(v % 10ULL);
            }
        } else if (cat < 65ULL) {
            uint64_t script = (r2 >> 4) % 6ULL;
            uint64_t v = r2 >> 8;
            if (script == 0ULL) {
                cp = 0xC0U + (uint32_t)(v % 23ULL);
            } else if (script == 1ULL) {
                cp = 0xE0U + (uint32_t)(v % 23ULL);
            } else if (script == 2ULL) {
                uint32_t idx = (uint32_t)(v % 26ULL);
                cp = (idx < 17U) ? (0x391U + idx) : (0x3A3U + (idx - 17U));
            } else if (script == 3ULL) {
                uint32_t idx = (uint32_t)(v % 26ULL);
                cp = (idx < 17U) ? (0x3B1U + idx) : (0x3C3U + (idx - 17U));
            } else if (script == 4ULL) {
                cp = 0x410U + (uint32_t)(v % 32ULL);
            } else {
                cp = 0x430U + (uint32_t)(v % 32ULL);
            }
        } else if (cat < 90ULL) {
            uint64_t sel = r2 & 7ULL;
            uint64_t v = r2 >> 8;
            if (sel == 0ULL) {
                cp = 0x2010U + (uint32_t)(v % 24ULL);
            } else if (sel == 1ULL) {
                cp = 0x2190U + (uint32_t)(v % 80ULL);
            } else {
                cp = 0x4E00U + (uint32_t)(v % 20902ULL);
            }
        } else {
            uint64_t v = r2 >> 8;
            if ((r2 & 1ULL) == 0ULL) {
                cp = 0x1F600U + (uint32_t)(v % 80ULL);
            } else {
                cp = 0x1D400U + (uint32_t)(v % 512ULL);
            }
        }
        pos = encode_cp(buf, pos, cp);
    }
    return pos;
}

static uint64_t hash_fnv1a(const uint8_t *p, int64_t len) {
    uint64_t h = 0xcbf29ce484222325ULL;
    const uint64_t prime = 0x00000100000001b3ULL;
    for (int64_t i = 0; i < len; i++) {
        h = (h ^ (uint64_t)p[i]) * prime;
    }
    return h;
}

__attribute__((noinline))
static uint64_t process_utf8(const uint8_t *in_buf, int64_t in_len, uint8_t *out_buf) {
    int64_t i = 0;
    int64_t o = 0;
    uint64_t total_cp = 0;
    uint64_t words = 0;
    uint64_t c1 = 0, c2 = 0, c3 = 0, c4 = 0;
    bool in_word = false;

    while (i < in_len) {
        uint32_t b0 = (uint32_t)in_buf[i];
        uint32_t cp = 0;
        if (b0 < 0x80U) {
            cp = b0;
            i += 1;
            c1 += 1;
        } else if ((b0 & 0xE0U) == 0xC0U) {
            if (i + 1 >= in_len || b0 < 0xC2U) return 0;
            uint32_t b1 = (uint32_t)in_buf[i + 1];
            if ((b1 & 0xC0U) != 0x80U) return 0;
            cp = ((b0 & 0x1FU) << 6) | (b1 & 0x3FU);
            i += 2;
            c2 += 1;
        } else if ((b0 & 0xF0U) == 0xE0U) {
            if (i + 2 >= in_len) return 0;
            uint32_t b1 = (uint32_t)in_buf[i + 1];
            uint32_t b2 = (uint32_t)in_buf[i + 2];
            if ((b1 & 0xC0U) != 0x80U || (b2 & 0xC0U) != 0x80U) return 0;
            if ((b0 == 0xE0U && b1 < 0xA0U) || (b0 == 0xEDU && b1 >= 0xA0U)) return 0;
            cp = ((b0 & 0x0FU) << 12) | ((b1 & 0x3FU) << 6) | (b2 & 0x3FU);
            i += 3;
            c3 += 1;
        } else if ((b0 & 0xF8U) == 0xF0U) {
            if (i + 3 >= in_len || b0 > 0xF4U) return 0;
            uint32_t b1 = (uint32_t)in_buf[i + 1];
            uint32_t b2 = (uint32_t)in_buf[i + 2];
            uint32_t b3 = (uint32_t)in_buf[i + 3];
            if ((b1 & 0xC0U) != 0x80U || (b2 & 0xC0U) != 0x80U || (b3 & 0xC0U) != 0x80U) return 0;
            if ((b0 == 0xF0U && b1 < 0x90U) || (b0 == 0xF4U && b1 > 0x8FU)) return 0;
            cp = ((b0 & 0x07U) << 18) | ((b1 & 0x3FU) << 12) | ((b2 & 0x3FU) << 6) | (b3 & 0x3FU);
            i += 4;
            c4 += 1;
        } else {
            return 0;
        }

        if (cp >= 0x41U && cp <= 0x5AU) {
            cp += 32U;
        } else if ((cp >= 0xC0U && cp <= 0xD6U) || (cp >= 0xD8U && cp <= 0xDEU)) {
            cp += 32U;
        } else if ((cp >= 0x391U && cp <= 0x3A1U) || (cp >= 0x3A3U && cp <= 0x3ABU)) {
            cp += 32U;
        } else if (cp >= 0x410U && cp <= 0x42FU) {
            cp += 32U;
        }

        total_cp += 1;
        bool is_word = (cp >= 0x61U && cp <= 0x7AU) || (cp >= 0x30U && cp <= 0x39U) ||
            cp == 0x5FU || (cp >= 0xC0U && cp <= 0x24FU) ||
            (cp >= 0x370U && cp <= 0x4FFU) || (cp >= 0x4E00U && cp <= 0x9FFFU) ||
            cp >= 0x10000U;
        if (is_word && !in_word) {
            words += 1;
        }
        in_word = is_word;

        o = encode_cp(out_buf, o, cp);
    }

    uint64_t h = hash_fnv1a(out_buf, o);
    return h ^ (total_cp * 0x9E3779B97F4A7C15ULL) ^ (words << 17) ^
        (c1 * 31ULL + c2 * 131ULL + c3 * 1313ULL + c4 * 13131ULL);
}

int main(void) {
    const int64_t target = 16 * 1024 * 1024;
    uint8_t *in_buf = (uint8_t *)malloc((size_t)target);
    uint8_t *out_buf = (uint8_t *)malloc((size_t)(target + 64));
    if (!in_buf || !out_buf) {
        free(in_buf);
        free(out_buf);
        return 1;
    }

    int64_t in_len = generate_utf8_corpus(in_buf, target);

    int64_t t0 = now_ns();
    uint64_t chk = 0;
    for (int iter = 0; iter < 3; iter++) {
        uint64_t step = process_utf8(in_buf, in_len, out_buf);
        chk = ((chk << 5) | (chk >> 59)) ^ step;
    }
    int64_t dt_ns = now_ns() - t0;

    int64_t final_chk = (int64_t)(chk & 0x7FFFFFFFFFFFFFFFULL);
    printf("time_ms=%.3f checksum=%lld\n", (double)dt_ns / 1e6, (long long)final_chk);
    free(in_buf);
    free(out_buf);
    return 0;
}
