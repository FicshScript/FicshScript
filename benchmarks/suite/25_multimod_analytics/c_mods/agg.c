// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

#include "c_mods/app.h"
#include <stdlib.h>
#include <string.h>

bool agg_init(AggTable *a, int64_t max_svcs) {
    a->items = (ServiceAgg *)calloc((size_t)max_svcs, sizeof(ServiceAgg));
    if (!a->items) return false;
    a->max_svcs = max_svcs;
    a->total_lines = 0;
    a->kept_lines = 0;
    for (int64_t i = 0; i < max_svcs; i++) a->items[i].svc_id = (int32_t)i;
    return true;
}

void agg_reset(AggTable *a) {
    memset(a->items, 0, (size_t)a->max_svcs * sizeof(ServiceAgg));
    for (int64_t i = 0; i < a->max_svcs; i++) a->items[i].svc_id = (int32_t)i;
    a->total_lines = 0;
    a->kept_lines = 0;
}

void agg_free(AggTable *a) {
    free(a->items);
    a->items = NULL;
}

void agg_record(AggTable *a, int32_t svc_id, const LogRecord *rec) {
    ServiceAgg *it = &a->items[svc_id];
    it->count += 1;
    if (rec->code >= 400) it->error_count += 1;
    it->sum_lat += rec->lat_us;
    if (rec->lat_us > it->max_lat) it->max_lat = rec->lat_us;
    it->sum_bytes += rec->bytes;

    int64_t v = rec->lat_us;
    int64_t b = 0;
    while (b < 15 && v > 1) {
        v >>= 1;
        b++;
    }
    it->hist[b] += 1;
}
