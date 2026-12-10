// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

use crate::types::LogRecord;

pub fn filter_record(rec: &LogRecord, svc: &[u8]) -> bool {
    if rec.ts <= 0 || rec.code < 200 || rec.code == 204 || rec.lat_us < 15 || rec.bytes <= 0 {
        return false;
    }
    if svc.len() == 7 && svc[4] == b'0' && svc[5] == b'0' && svc[6] == b'0' && rec.code < 400 {
        return false;
    }
    true
}
