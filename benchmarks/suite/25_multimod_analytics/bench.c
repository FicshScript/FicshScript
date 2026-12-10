// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

#include "c_mods/app.h"
#include <stdio.h>
#include <time.h>

static int64_t now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (int64_t)ts.tv_sec * 1000000000LL + (int64_t)ts.tv_nsec;
}

static void generate_logs(StrBuf *sb, int64_t n_lines) {
    uint64_t st = 0x25A1109202612000ULL;
    const int64_t codes[8] = {200, 200, 200, 201, 204, 400, 404, 500};
    for (int64_t i = 0; i < n_lines; i++) {
        uint64_t r1 = splitmix64(&st);
        uint64_t r2 = splitmix64(&st);
        int64_t ts = 1700000000 + i * 10 + (int64_t)(r1 & 7ULL);

        uint64_t p = (r1 >> 4) & 1023ULL;
        int64_t svc_idx = 0;
        if (p < 400ULL) {
            svc_idx = (int64_t)(p & 3ULL);
        } else if (p < 750ULL) {
            svc_idx = 4 + (int64_t)((p >> 2) % 12ULL);
        } else {
            svc_idx = 16 + (int64_t)((r1 >> 16) % 48ULL);
        }

        int64_t code = codes[(r2 >> 4) & 7ULL];
        int64_t lat = 0;
        if ((r2 & 31ULL) == 0ULL) {
            lat = 1000 + (int64_t)((r2 >> 20) % 50000ULL);
        } else if ((r2 & 7ULL) == 0ULL) {
            lat = 100 + (int64_t)((r2 >> 20) % 900ULL);
        } else {
            lat = 5 + (int64_t)((r2 >> 20) % 120ULL);
        }

        int64_t bytes = 0;
        if (code != 204) {
            bytes = 64 + (int64_t)((r2 >> 36) % 16384ULL);
        }

        strbuf_push_cstr(sb, "ts=");
        strbuf_push_i64(sb, ts);
        strbuf_push_cstr(sb, " svc=svc-");
        strbuf_push_byte(sb, (uint8_t)(48 + (svc_idx / 100) % 10));
        strbuf_push_byte(sb, (uint8_t)(48 + (svc_idx / 10) % 10));
        strbuf_push_byte(sb, (uint8_t)(48 + svc_idx % 10));
        strbuf_push_cstr(sb, " code=");
        strbuf_push_i64(sb, code);
        strbuf_push_cstr(sb, " lat=");
        strbuf_push_i64(sb, lat);
        strbuf_push_cstr(sb, " bytes=");
        strbuf_push_i64(sb, bytes);
        strbuf_push_byte(sb, '\n');
    }
}

int main(void) {
    StrBuf log_sb;
    strbuf_init(&log_sb, 8 * 1024 * 1024);
    generate_logs(&log_sb, NUM_LINES);

    InternTable tbl;
    if (!intern_init(&tbl, INTERN_CAP, ARENA_CAP, MAX_SVCS)) {
        intern_free(&tbl);
        strbuf_free(&log_sb);
        return 1;
    }

    AggTable agg;
    if (!agg_init(&agg, MAX_SVCS)) {
        agg_free(&agg);
        intern_free(&tbl);
        strbuf_free(&log_sb);
        return 1;
    }

    StrBuf out_sb;
    strbuf_init(&out_sb, 16384);

    const uint8_t *log_data = log_sb.data;
    int64_t log_len = log_sb.len;

    int64_t t0 = now_ns();
    uint64_t chk = 0;
    for (int pass = 0; pass < NUM_PASSES; pass++) {
        intern_reset(&tbl);
        agg_reset(&agg);
        int64_t pos = 0;
        LogRecord rec;
        while (lex_line(log_data, log_len, &pos, &rec)) {
            agg.total_lines += 1;
            int32_t sid = intern_str(&tbl, log_data, rec.svc_off, rec.svc_len);
            if (sid >= 0) {
                const uint8_t *sptr = intern_name_ptr(&tbl, sid);
                int64_t slen = intern_name_len(&tbl, sid);
                if (filter_record(&rec, sptr, slen)) {
                    agg.kept_lines += 1;
                    agg_record(&agg, sid, &rec);
                }
            }
        }
        uint64_t pass_chk = report_build(&agg, &tbl, &out_sb);
        chk = ((chk << 7) | (chk >> 57)) ^ pass_chk;
    }
    int64_t dt_ns = now_ns() - t0;

    int64_t final_chk = (int64_t)(chk & 0x7FFFFFFFFFFFFFFFULL);
    printf("time_ms=%.3f checksum=%lld\n", (double)dt_ns / 1e6, (long long)final_chk);

    strbuf_free(&out_sb);
    agg_free(&agg);
    intern_free(&tbl);
    strbuf_free(&log_sb);
    return 0;
}
