// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

package filter

import "ficshbench/25_multimod_analytics/go_app/types"

func FilterRecord(rec *types.LogRecord, svc []byte) bool {
	if rec.Ts <= 0 || rec.Code < 200 || rec.Code == 204 || rec.LatUs < 15 || rec.Bytes <= 0 {
		return false
	}
	if len(svc) == 7 && svc[4] == '0' && svc[5] == '0' && svc[6] == '0' && rec.Code < 400 {
		return false
	}
	return true
}
