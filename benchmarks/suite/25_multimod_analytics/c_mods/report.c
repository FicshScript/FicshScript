// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

#include "c_mods/app.h"
#include <string.h>

uint64_t report_build(const AggTable *a, const InternTable *tbl, StrBuf *out_buf) {
    int32_t order[128];
    int64_t n_act = 0;
    int64_t n_svcs = (int64_t)tbl->num_svcs;
    for (int64_t i = 0; i < n_svcs; i++) {
        if (a->items[i].count > 0) {
            order[n_act++] = (int32_t)i;
        }
    }

    for (int64_t i = 1; i < n_act; i++) {
        int32_t key_id = order[i];
        int64_t key_lat = a->items[key_id].sum_lat;
        int64_t j = i - 1;
        while (j >= 0) {
            int32_t cur_id = order[j];
            int64_t cur_lat = a->items[cur_id].sum_lat;
            if (cur_lat < key_lat || (cur_lat == key_lat && cur_id > key_id)) {
                order[j + 1] = cur_id;
                j--;
            } else {
                break;
            }
        }
        order[j + 1] = key_id;
    }

    out_buf->len = 0;
    if (out_buf->data) out_buf->data[0] = 0;

    int64_t top = n_act > 24 ? 24 : n_act;
    for (int64_t i = 0; i < top; i++) {
        int32_t sid = order[i];
        const ServiceAgg *it = &a->items[sid];
        const uint8_t *sptr = intern_name_ptr(tbl, sid);
        int64_t slen = intern_name_len(tbl, sid);
        strbuf_reserve(out_buf, slen + 128);
        memcpy(out_buf->data + out_buf->len, sptr, (size_t)slen);
        out_buf->len += slen;
        out_buf->data[out_buf->len] = 0;

        strbuf_push_cstr(out_buf, ":n=");
        strbuf_push_i64(out_buf, it->count);
        strbuf_push_cstr(out_buf, ",e=");
        strbuf_push_i64(out_buf, it->error_count);
        strbuf_push_cstr(out_buf, ",s=");
        strbuf_push_i64(out_buf, it->sum_lat);
        strbuf_push_cstr(out_buf, ",m=");
        strbuf_push_i64(out_buf, it->max_lat);
        strbuf_push_cstr(out_buf, ",b=");
        strbuf_push_i64(out_buf, it->sum_bytes);
        strbuf_push_cstr(out_buf, ",h=[");
        for (int64_t b = 0; b < HIST_BUCKETS; b++) {
            if (b > 0) strbuf_push_byte(out_buf, ',');
            strbuf_push_i64(out_buf, it->hist[b]);
        }
        strbuf_push_cstr(out_buf, "]\n");
    }

    uint64_t h = hash_fnv1a(out_buf->data, out_buf->len);
    return h ^ ((uint64_t)a->total_lines * 0x9E3779B97F4A7C15ULL) ^
        ((uint64_t)a->kept_lines << 13) ^ ((uint64_t)n_act * 131ULL);
}
