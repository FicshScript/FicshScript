#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# K4-ct regression suite:
#   1. Multi-kernel limit errors reported together in one compile.
#   2. --check reports geometry and @shared limit errors without codegen.
#   3. --diagnostics=json outputs "code":"gpu_limit" with non-null file and positive line.
#   4. Register-budget warning on nvidia:sm_62 (uses GPU_ERR_CONFIG).
#   5. Per-target F2 `when gpu_arch == "gfx950"` 100 KiB @shared vs 16 KiB on gfx1101.

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
. "$ROOT/tests/gpu/gpu_env.sh"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

# 1. Multiple kernels violating limits report all errors together
cat > "$WORK/multi.fsc" << 'EOF'
@kernel(workgroup = [2048, 1, 1])
fn k1(out: []global u32) { out[@global_id_x()] = 1u32 }

@kernel(workgroup = [64, 1, 1])
fn k2(out: []global u32) {
    @shared var big: [20480]u32
    big[0] = 2u32
    @barrier_workgroup()
    if out.len > 0 { out[0] = big[0] }
}

fn main() -> i64 { return 0 }
EOF

rc=0
"$FICSHC" --gpu=vulkan:1.4 "$WORK/multi.fsc" -o "$WORK/multi.out" > /dev/null 2> "$WORK/multi.err" || rc=$?
[ "$rc" -eq 1 ] || { echo "FAIL: multi limit errors expected rc=1, got $rc"; exit 1; }
grep -q "kernel 'k1':" "$WORK/multi.err" || { echo "FAIL: missing k1 error"; cat "$WORK/multi.err"; exit 1; }
grep -q "kernel 'k2':" "$WORK/multi.err" || { echo "FAIL: missing k2 error"; cat "$WORK/multi.err"; exit 1; }
echo "  ok: multi-kernel limit errors reported together"

# 2. --check catches both geometry and @shared limit errors without codegen
rc=0
"$FICSHC" --check --gpu=vulkan:1.4 "$WORK/multi.fsc" > /dev/null 2> "$WORK/chk.err" || rc=$?
[ "$rc" -eq 1 ] || { echo "FAIL: --check limit expected rc=1, got $rc"; exit 1; }
grep -q "allows at most 1024 per workgroup" "$WORK/chk.err" || { echo "FAIL: --check missing wg error"; cat "$WORK/chk.err"; exit 1; }
grep -q "allows at most 65536 bytes per workgroup" "$WORK/chk.err" || { echo "FAIL: --check missing lds error"; cat "$WORK/chk.err"; exit 1; }
echo "  ok: --check reports geometry & @shared limit errors"

# 3. --diagnostics=json emits code=gpu_limit with non-null file and positive line
rc=0
"$FICSHC" --diagnostics=json --gpu=vulkan:1.4 "$WORK/multi.fsc" -o "$WORK/multi.out" > "$WORK/json.out" 2>&1 || rc=$?
[ "$rc" -eq 1 ] || { echo "FAIL: json limit expected rc=1, got $rc"; exit 1; }
python3 - "$WORK/json.out" << 'PY'
import json, sys
objs = [json.loads(line) for line in open(sys.argv[1]).read().splitlines() if line.strip().startswith("{")]
lim = [o for o in objs if o.get("code") == "gpu_limit"]
assert len(lim) >= 2, objs
for o in lim:
    assert isinstance(o.get("file"), str) and o["file"].endswith("multi.fsc"), o
    assert isinstance(o.get("line"), int) and o["line"] > 0, o
PY
echo "  ok: --diagnostics=json emits code='gpu_limit' with file and line"

# 4. Fixed-workgroup occupancy cap on nvidia:sm_62 (K1 caps 512-thread heavy kernel to <=64 regs so it fits 32K regfile)
cat > "$WORK/reg_warn.fsc" << 'EOF'
@kernel(workgroup = [512, 1, 1])
fn heavy(out: []global u64, x: u64) {
    var a0 = x + 1u64; var a1 = x + 2u64; var a2 = x + 3u64; var a3 = x + 4u64
    var a4 = x + 5u64; var a5 = x + 6u64; var a6 = x + 7u64; var a7 = x + 8u64
    var a8 = x + 9u64; var a9 = x + 10u64; var a10 = x + 11u64; var a11 = x + 12u64
    var a12 = x + 13u64; var a13 = x + 14u64; var a14 = x + 15u64; var a15 = x + 16u64
    var a16 = x + 17u64; var a17 = x + 18u64; var a18 = x + 19u64; var a19 = x + 20u64
    var i: u64 = 0u64
    while i < 8u64 {
        a0 = a0 * 3u64 + a1; a1 = a1 * 5u64 + a2; a2 = a2 * 7u64 + a3; a3 = a3 * 11u64 + a4
        a4 = a4 * 13u64 + a5; a5 = a5 * 17u64 + a6; a6 = a6 * 19u64 + a7; a7 = a7 * 23u64 + a8
        a8 = a8 * 29u64 + a9; a9 = a9 * 31u64 + a10; a10 = a10 * 37u64 + a11; a11 = a11 * 41u64 + a12
        a12 = a12 * 43u64 + a13; a13 = a13 * 47u64 + a14; a14 = a14 * 53u64 + a15; a15 = a15 * 59u64 + a16
        a16 = a16 * 61u64 + a17; a17 = a17 * 67u64 + a18; a18 = a18 * 71u64 + a19; a19 = a19 * 73u64 + a0
        i += 1u64
    }
    let idx = @global_id_x()
    if idx < 1u32 {
        out[idx] = a0 + a1 + a2 + a3 + a4 + a5 + a6 + a7 + a8 + a9 + a10 + a11 + a12 + a13 + a14 + a15 + a16 + a17 + a18 + a19
    }
}
fn main() -> i64 { return 0 }
EOF

"$FICSHC" -O0 --gpu=nvidia:sm_62 --debug-gpu=report "$WORK/reg_warn.fsc" -o "$WORK/reg_warn.out" > /dev/null 2> "$WORK/reg_warn.err"
python3 - "$WORK/reg_warn.err" << 'PY'
import re, sys
txt = open(sys.argv[1]).read()
m = re.search(r"\[gpu-nv\] sm_62 kernel=heavy regs=(\d+) reg_cap=(\d+) max_wg=(\d+)", txt)
assert m, f"missing sm_62 report line in:\n{txt}"
regs, cap, mwg = int(m.group(1)), int(m.group(2)), int(m.group(3))
assert cap == 64 and regs <= 64 and mwg == 512, (regs, cap, mwg)
PY
echo "  ok: nvidia:sm_62 512-thread heavy kernel capped to <=64 regs (max_wg=512)"

# 5. Per-target F2 `when gpu_arch == "gfx950"` @shared sizing compiles across gfx950 + gfx1101
cat > "$WORK/f2_lds.fsc" << 'EOF'
@kernel(workgroup = [64, 1, 1])
fn k(out: []global u32) {
    when gpu_arch == "gfx950" {
        @shared var tile: [25600]u32 // 100 KiB fits gfx950 (160 KiB), not gfx1101 (64 KiB)
        tile[0] = 1u32
        @barrier_workgroup()
        if out.len > 0 { out[0] = tile[0] }
    } else {
        @shared var tile: [4096]u32 // 16 KiB
        tile[0] = 2u32
        @barrier_workgroup()
        if out.len > 0 { out[0] = tile[0] }
    }
}
fn main() -> i64 { return 0 }
EOF

"$FICSHC" -O2 --gpu=amd:gfx950,amd:gfx1101 "$WORK/f2_lds.fsc" -o "$WORK/f2_lds.out"
echo "  ok: F2 per-target gfx950 100 KiB @shared vs gfx1101 16 KiB compiled cleanly"

gpu_summary
echo "PASS: test_k4_ct_limits.sh"
