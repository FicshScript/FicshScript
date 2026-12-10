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

#define COL_N 8388608LL
#define COL_CHUNK 1024LL
#define COL_REGIONS 64LL
#define COL_PASSES 3LL

static int64_t now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (int64_t)ts.tv_sec * 1000000000LL + (int64_t)ts.tv_nsec;
}

typedef struct {
    int64_t count;
    int64_t sum;
    int64_t min;
    int64_t max;
} RegionAgg;

__attribute__((noinline))
static void run_columnar(
    const uint8_t * restrict ts_stream,
    const uint8_t * restrict val_stream,
    const uint16_t * restrict meta_col,
    RegionAgg * restrict agg
) {
    uint64_t ts_buf[COL_CHUNK];
    int64_t val_buf[COL_CHUNK];

    for (int64_t pass = 0; pass < COL_PASSES; pass++) {
        int64_t ts_pos = 0;
        int64_t val_pos = 0;
        uint64_t ts_acc = 0;
        int64_t val_acc = 0;

        for (int64_t base = 0; base < COL_N; base += COL_CHUNK) {
            for (int64_t j = 0; j < COL_CHUNK; j++) {
                uint64_t v = 0;
                unsigned sh = 0;
                for (;;) {
                    uint8_t b = ts_stream[ts_pos++];
                    v |= (uint64_t)(b & 0x7FU) << sh;
                    if ((b & 0x80U) == 0) break;
                    sh += 7;
                }
                ts_acc += v;
                ts_buf[j] = ts_acc;
            }

            for (int64_t j = 0; j < COL_CHUNK; j++) {
                uint64_t zz = 0;
                unsigned sh = 0;
                for (;;) {
                    uint8_t b = val_stream[val_pos++];
                    zz |= (uint64_t)(b & 0x7FU) << sh;
                    if ((b & 0x80U) == 0) break;
                    sh += 7;
                }
                int64_t d = (int64_t)((zz >> 1) ^ (0ULL - (zz & 1ULL)));
                val_acc += d;
                val_buf[j] = val_acc;
            }

            for (int64_t j = 0; j < COL_CHUNK; j++) {
                uint64_t m = (uint64_t)meta_col[base + j];
                uint64_t flags = m & 0xFULL;
                uint64_t cat = (m >> 4) & 0x3FULL;
                int64_t region = (int64_t)((m >> 10) & 0x3FULL);
                int64_t val = val_buf[j];
                uint64_t ts = ts_buf[j];

                int64_t p_flags = ((flags & 5ULL) == 1ULL) ? 1 : 0;
                int64_t p_cat = ((cat >= 8ULL) ? 1 : 0) & ((cat <= 42ULL) ? 1 : 0);
                int64_t p_val = ((val > -500) ? 1 : 0) & ((val < 5000) ? 1 : 0);
                int64_t p_ts = ((ts & 3ULL) != 0ULL) ? 1 : 0;
                int64_t pass_row = p_flags & p_cat & p_val & p_ts;
                uint64_t umask = 0ULL - (uint64_t)pass_row;

                agg[region].count += pass_row;
                agg[region].sum += (int64_t)((uint64_t)val & umask);
                int64_t cur_min = agg[region].min;
                int64_t cur_max = agg[region].max;
                int64_t cmin = (int64_t)(((uint64_t)val & umask) | ((uint64_t)cur_min & (~umask)));
                int64_t cmax = (int64_t)(((uint64_t)val & umask) | ((uint64_t)cur_max & (~umask)));
                if (cmin < cur_min) agg[region].min = cmin;
                if (cmax > cur_max) agg[region].max = cmax;
            }
        }
    }
}

int main(void) {
    size_t stream_cap = (size_t)(COL_N * 4);
    uint8_t *ts_stream = (uint8_t *)malloc(stream_cap);
    uint8_t *val_stream = (uint8_t *)malloc(stream_cap);
    uint16_t *meta_col = (uint16_t *)malloc((size_t)COL_N * sizeof(uint16_t));
    if (!ts_stream || !val_stream || !meta_col) {
        free(ts_stream);
        free(val_stream);
        free(meta_col);
        return 1;
    }

    uint64_t state = 0x243F6A8885A308D3ULL;
    int64_t prev_val = 1000;
    int64_t ts_len = 0;
    int64_t val_len = 0;

    for (int64_t i = 0; i < COL_N; i++) {
        state += 0x9E3779B97F4A7C15ULL;
        uint64_t z = state;
        z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9ULL;
        z = (z ^ (z >> 27)) * 0x94D049BB133111EBULL;
        uint64_t r = z ^ (z >> 31);

        uint64_t sel = r & 15ULL;
        uint64_t ts_delta = 0;
        if (sel == 0ULL) {
            ts_delta = 16384ULL + ((r >> 8) & 0x7FFFULL);
        } else if ((sel & 3ULL) == 0ULL) {
            ts_delta = 128ULL + ((r >> 8) & 0x3FFFULL);
        } else {
            ts_delta = 1ULL + ((r >> 8) & 0x7EULL);
        }

        uint64_t tv = ts_delta;
        for (;;) {
            uint8_t b = (uint8_t)(tv & 0x7FULL);
            tv >>= 7;
            if (tv == 0) {
                ts_stream[ts_len++] = b;
                break;
            }
            ts_stream[ts_len++] = (uint8_t)(b | 0x80U);
        }

        int64_t cur_val = 0;
        if (((r >> 20) & 7ULL) == 0ULL) {
            cur_val = (int64_t)((r >> 23) % 16000ULL) - 1500;
        } else {
            cur_val = prev_val + (int64_t)((r >> 23) % 120ULL) - 60;
        }
        if (cur_val < -2000 || cur_val > 15000) {
            cur_val = (int64_t)((r >> 32) % 6000ULL) - 1000;
        }
        int64_t vdelta = cur_val - prev_val;
        prev_val = cur_val;

        uint64_t uv = (uint64_t)vdelta;
        uint64_t neg = 0ULL - (uint64_t)(vdelta < 0);
        uint64_t zz = (uv << 1) ^ neg;
        for (;;) {
            uint8_t b = (uint8_t)(zz & 0x7FULL);
            zz >>= 7;
            if (zz == 0) {
                val_stream[val_len++] = b;
                break;
            }
            val_stream[val_len++] = (uint8_t)(b | 0x80U);
        }

        uint16_t flags = (uint16_t)((r >> 40) & 0xFULL);
        uint16_t cat = (uint16_t)((r >> 44) & 0x3FULL);
        uint16_t region = (uint16_t)((r >> 50) & 0x3FULL);
        meta_col[i] = (uint16_t)((flags & 0xFU) | ((cat & 0x3FU) << 4) | ((region & 0x3FU) << 10));
    }

    RegionAgg agg[COL_REGIONS];
    for (int64_t r = 0; r < COL_REGIONS; r++) {
        agg[r].count = 0;
        agg[r].sum = 0;
        agg[r].min = INT64_MAX;
        agg[r].max = INT64_MIN;
    }

    int64_t t0 = now_ns();
    run_columnar(ts_stream, val_stream, meta_col, agg);
    int64_t dt_ns = now_ns() - t0;

    uint64_t chk_acc = 0x9E3779B97F4A7C15ULL;
    for (int64_t r = 0; r < COL_REGIONS; r++) {
        chk_acc ^= (uint64_t)agg[r].count * 0xBF58476D1CE4E5B9ULL;
        chk_acc = (chk_acc << 11) | (chk_acc >> 53);
        chk_acc ^= (uint64_t)agg[r].sum * 0x94D049BB133111EBULL;
        chk_acc = (chk_acc << 7) | (chk_acc >> 57);
        chk_acc ^= (uint64_t)agg[r].min;
        chk_acc ^= ((uint64_t)agg[r].max) << 13;
    }
    int64_t chk = (int64_t)(chk_acc & 0x7FFFFFFFFFFFFFFFULL);

    printf("time_ms=%.3f checksum=%lld\n", (double)dt_ns / 1e6, (long long)chk);

    free(ts_stream);
    free(val_stream);
    free(meta_col);
    return 0;
}
