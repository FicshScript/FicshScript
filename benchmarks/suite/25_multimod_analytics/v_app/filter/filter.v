// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

module filter

import types

pub fn filter_record(rec &types.LogRecord, arena []u8, svc_off int, svc_len int) bool {
	if rec.ts <= 0 || rec.code < 200 || rec.code == 204 || rec.lat_us < 15 || rec.bytes <= 0 {
		return false
	}
	if svc_len == 7 && arena[svc_off + 4] == `0` && arena[svc_off + 5] == `0`
		&& arena[svc_off + 6] == `0` && rec.code < 400 {
		return false
	}
	return true
}
