// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

#include "c_mods/app.h"

static inline int64_t skip_to_eq(const uint8_t *buf, int64_t len, int64_t p) {
    while (p < len && buf[p] != '=' && buf[p] != '\n') p++;
    if (p < len && buf[p] == '=') p++;
    return p;
}

static inline int64_t parse_uint(const uint8_t *buf, int64_t len, int64_t p, int64_t *out_val) {
    int64_t v = 0;
    while (p < len) {
        uint8_t ch = buf[p];
        if (ch >= '0' && ch <= '9') {
            v = v * 10 + (int64_t)(ch - '0');
            p++;
        } else {
            break;
        }
    }
    *out_val = v;
    return p;
}

bool lex_line(const uint8_t *buf, int64_t len, int64_t *pos_ptr, LogRecord *rec) {
    int64_t p = *pos_ptr;
    if (p >= len) return false;

    p = skip_to_eq(buf, len, p);
    int64_t ts = 0;
    p = parse_uint(buf, len, p, &ts);

    p = skip_to_eq(buf, len, p);
    int64_t svc_off = p;
    while (p < len && buf[p] != ' ' && buf[p] != '\n') p++;
    int64_t svc_len = p - svc_off;

    p = skip_to_eq(buf, len, p);
    int64_t code = 0;
    p = parse_uint(buf, len, p, &code);

    p = skip_to_eq(buf, len, p);
    int64_t lat = 0;
    p = parse_uint(buf, len, p, &lat);

    p = skip_to_eq(buf, len, p);
    int64_t bytes = 0;
    p = parse_uint(buf, len, p, &bytes);

    while (p < len && buf[p] != '\n') p++;
    if (p < len && buf[p] == '\n') p++;

    rec->ts = ts;
    rec->svc_off = svc_off;
    rec->svc_len = svc_len;
    rec->code = code;
    rec->lat_us = lat;
    rec->bytes = bytes;
    *pos_ptr = p;
    return true;
}
