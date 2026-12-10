#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# NV-P1 regression test: spilled NVRC_PRED operands in s0/s1/s2/pred (e.g. VOTE) must
# reload into P5/P6 scratch predicates instead of a GPR mapped to PT (=1).

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC_ARG="${1:-$ROOT/build/ficshc}"
FICSHC="$(cd "$(dirname "$FICSHC_ARG")" && pwd)/$(basename "$FICSHC_ARG")"
. "$ROOT/tests/gpu/gpu_env.sh"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

SRC="$WORK/pred_spill.fsc"
cat > "$SRC" << 'EOF'
import std.gpu

@kernel(workgroup = [32, 1, 1])
fn pred_spill_k(out: []global u32, inp: []const global u32, n: u32) {
    let gid = @global_id_x()
    let lane = @subgroup_lane()
    if gid >= n { return }
    let x = inp[gid]
    // Force many bounds traps / predicates + multiple subgroup votes so NVRC_PRED spills
    var acc: u32 = 0u32
    var round: u32 = 0u32
    while round < 3u32 {
        let p0 = x > 1000u32
        let p1 = lane < 5u32
        let p2 = (x & 1u32) != 0u32 && lane > 28u32
        let b0 = @subgroup_ballot(p0) as u32
        let b1 = @subgroup_ballot(p1) as u32
        let a0 = @subgroup_any(p0)
        let a1 = @subgroup_all(p1)
        let a2 = @subgroup_any(p2)
        if b0 != 0u32 { acc += 100000u32 }
        if a0 { acc += 200000u32 }
        if a1 { acc += 400000u32 }
        if a2 { acc += 800000u32 }
        acc = acc ^ b1
        round += 1u32
    }
    out[gid] = acc
}

fn main() -> i64 { return 0 }
EOF

python3 -I - "$ROOT/tools" "$FICSHC" "$SRC" "$ROOT/tests/gpu/p1b_scan_hist.fsc" "$WORK" << 'PY'
import os, struct, sys
tools, ficshc, src, scan_src, work = sys.argv[1:6]
sys.path.insert(0, tools)
import run_gpu_isa_sim as R

for sm in ("sm_61", "sm_70", "sm_89", "sm_90"):
    cubin = R.compile_gpu(ficshc, f"nvidia:{sm}", src, os.path.join(work, sm))
    mem = R.make_mem("nvidia")
    n = 32
    # All inp[i] <= 31 < 1000 and all (inp[i] & 1) == 0 -> p0=false, p2=false, p1=(lane < 5)
    inp = [i * 2 for i in range(n)]
    p_out = mem.alloc(n * 4, tag="out")
    p_in = mem.alloc(n * 4, struct.pack(f"<{n}I", *inp), tag="in")
    p_trap = mem.alloc(64, b"\x00" * 64, tag="trap")
    args = R.pack_slice(p_out, n) + R.pack_slice(p_in, n) + struct.pack("<I", n)
    R.run_bin("nvidia", cubin, "pred_spill_k", (1, 1, 1), (32, 1, 1), mem, args, trap_addr=p_trap, has_traps=True)
    got = struct.unpack(f"<{n}I", mem.read_bytes(p_out, n * 4))
    # 3 rounds XOR of b1 = 0x1F (bits 0..4), with a0=false, a1=false, a2=false
    exp = 0x1F ^ 0x1F ^ 0x1F
    for i in range(n):
        assert got[i] == exp, f"{sm} pred_spill_k out[{i}]=0x{got[i]:x} != expected 0x{exp:x}"

    # Also simulate p1b_scan_hist.fsc:subgroup_ops and verify ballot slots (even lanes = 0x55555555)
    cubin2 = R.compile_gpu(ficshc, f"nvidia:{sm}", scan_src, os.path.join(work, "scan_" + sm))
    mem2 = R.make_mem("nvidia")
    p_oi = mem2.alloc(32 * 16 * 4, tag="oi")
    p_ou = mem2.alloc(32 * 4 * 8, tag="ou")
    p_meta = mem2.alloc(16, tag="meta")
    args2 = R.pack_slice(p_oi, 32 * 16) + R.pack_slice(p_ou, 32 * 4) + R.pack_slice(p_meta, 4) + struct.pack("<I", 32)
    R.run_bin("nvidia", cubin2, "subgroup_ops", (1, 1, 1), (32, 1, 1), mem2, args2, trap_addr=p_trap, has_traps=True)
    oi = struct.unpack("<512i", mem2.read_bytes(p_oi, 512 * 4))
    for i in range(32):
        b = i * 16
        assert oi[b + 0] == (1 if i == 0 else 0), f"{sm} elect lane {i}: {oi[b+0]}"
        assert oi[b + 1] == 1, f"{sm} all lane {i}: {oi[b+1]}"
        assert oi[b + 2] == 1, f"{sm} any lane {i}: {oi[b+2]}"
        assert (oi[b + 3] & 0xFFFFFFFF) == 0x55555555, f"{sm} ballot lane {i}: 0x{oi[b+3] & 0xFFFFFFFF:x} != 0x55555555"

print("  ok: pred_spill_k + subgroup_ops (NVRC_PRED spills in VOTE/Sel/guard) simulated accurately on sm_61..sm_90")
PY

gpu_summary
