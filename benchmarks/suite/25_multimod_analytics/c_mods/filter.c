// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

#include "c_mods/app.h"

bool filter_record(const LogRecord *rec, const uint8_t *svc_ptr, int64_t svc_len) {
    if (rec->ts <= 0 || rec->code < 200 || rec->code == 204 || rec->lat_us < 15 || rec->bytes <= 0) {
        return false;
    }
    if (svc_len == 7 && svc_ptr[4] == '0' && svc_ptr[5] == '0' &&
        svc_ptr[6] == '0' && rec->code < 400) {
        return false;
    }
    return true;
}
