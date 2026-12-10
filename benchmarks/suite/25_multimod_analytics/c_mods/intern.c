// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

#include "c_mods/app.h"
#include <stdlib.h>
#include <string.h>

bool intern_init(InternTable *t, int64_t cap, int64_t arena_cap, int32_t max_svcs) {
    t->arena = (uint8_t *)malloc((size_t)arena_cap);
    t->slots_hash = (uint64_t *)malloc((size_t)cap * sizeof(uint64_t));
    t->slots_off = (int64_t *)malloc((size_t)cap * sizeof(int64_t));
    t->slots_len = (int64_t *)malloc((size_t)cap * sizeof(int64_t));
    t->slots_id = (int32_t *)malloc((size_t)cap * sizeof(int32_t));
    t->svc_off = (int64_t *)malloc((size_t)max_svcs * sizeof(int64_t));
    t->svc_len = (int64_t *)malloc((size_t)max_svcs * sizeof(int64_t));
    if (!t->arena || !t->slots_hash || !t->slots_off || !t->slots_len ||
        !t->slots_id || !t->svc_off || !t->svc_len) {
        return false;
    }
    t->arena_len = 0;
    t->arena_cap = arena_cap;
    t->cap = cap;
    t->num_svcs = 0;
    t->max_svcs = max_svcs;
    for (int64_t i = 0; i < cap; i++) t->slots_id[i] = -1;
    return true;
}

void intern_reset(InternTable *t) {
    t->arena_len = 0;
    t->num_svcs = 0;
    for (int64_t i = 0; i < t->cap; i++) t->slots_id[i] = -1;
}

void intern_free(InternTable *t) {
    free(t->arena); t->arena = NULL;
    free(t->slots_hash); t->slots_hash = NULL;
    free(t->slots_off); t->slots_off = NULL;
    free(t->slots_len); t->slots_len = NULL;
    free(t->slots_id); t->slots_id = NULL;
    free(t->svc_off); t->svc_off = NULL;
    free(t->svc_len); t->svc_len = NULL;
}

int32_t intern_str(InternTable *t, const uint8_t *buf, int64_t off, int64_t slen) {
    const uint8_t *sp = buf + off;
    uint64_t h = hash_fnv1a(sp, slen);
    int64_t mask = t->cap - 1;
    int64_t idx = (int64_t)h & mask;

    for (;;) {
        int32_t sid = t->slots_id[idx];
        if (sid < 0) {
            int32_t id = t->num_svcs;
            if (id >= t->max_svcs || t->arena_len + slen + 1 > t->arena_cap) return -1;
            int64_t dst_off = t->arena_len;
            memcpy(t->arena + dst_off, sp, (size_t)slen);
            t->arena[dst_off + slen] = 0;
            t->arena_len = dst_off + slen + 1;
            t->slots_hash[idx] = h;
            t->slots_off[idx] = dst_off;
            t->slots_len[idx] = slen;
            t->slots_id[idx] = id;
            t->svc_off[id] = dst_off;
            t->svc_len[id] = slen;
            t->num_svcs = id + 1;
            return id;
        }
        if (t->slots_hash[idx] == h && t->slots_len[idx] == slen) {
            if (memcmp(t->arena + t->slots_off[idx], sp, (size_t)slen) == 0) {
                return sid;
            }
        }
        idx = (idx + 1) & mask;
    }
}

const uint8_t *intern_name_ptr(const InternTable *t, int32_t id) {
    return t->arena + t->svc_off[id];
}

int64_t intern_name_len(const InternTable *t, int32_t id) {
    return t->svc_len[id];
}
