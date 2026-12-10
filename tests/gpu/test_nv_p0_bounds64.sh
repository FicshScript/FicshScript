#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# NV-P0 regression test: indexing a small slice with (1u64 << 32) + 5u64 must
# compare all 64 bits and trap cleanly on SASS without overwriting out[5].

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC_ARG="${1:-$ROOT/build/ficshc}"
FICSHC="$(cd "$(dirname "$FICSHC_ARG")" && pwd)/$(basename "$FICSHC_ARG")"
. "$ROOT/tests/gpu/gpu_env.sh"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

SRC="$WORK/bounds64.fsc"
cat > "$SRC" << 'EOF'
import std.gpu

@kernel(workgroup = [32, 1, 1])
fn bounds64_k(out: []global u32, idx: u64) {
    let tid = @global_id_x()
    if tid == 0u32 {
        out[idx] = 0x12345678u32
    }
}

fn main() -> i64 { return 0 }
EOF

python3 -I - "$ROOT/tools" "$FICSHC" "$SRC" "$WORK" << 'PY'
import os, struct, sys
tools, ficshc, src, work = sys.argv[1:5]
sys.path.insert(0, tools)
import run_gpu_isa_sim as R

for sm in ("sm_61", "sm_70", "sm_89", "sm_90"):
    cubin = R.compile_gpu(ficshc, f"nvidia:{sm}", src, os.path.join(work, sm))

    # 1. OOB high-bit index (2^32 + 5) into 16-element slice must trap and not write out[5].
    mem = R.make_mem("nvidia")
    n = 16
    init_words = [0xCAFE0000 + i for i in range(n)]
    p_out = mem.alloc(n * 4, struct.pack(f"<{n}I", *init_words), tag="out_oob")
    p_trap = mem.alloc(64, b"\x00" * 64, tag="trap_oob")
    idx_oob = (1 << 32) + 5
    args = R.pack_slice(p_out, n) + struct.pack("<Q", idx_oob)
    R.run_bin("nvidia", cubin, "bounds64_k", (1, 1, 1), (32, 1, 1), mem, args, trap_addr=p_trap, has_traps=True)
    got_oob = struct.unpack(f"<{n}I", mem.read_bytes(p_out, n * 4))
    assert got_oob[5] == init_words[5], f"{sm}: OOB idx=(1<<32)+5 overwrote out[5] with 0x{got_oob[5]:x}"
    trap_words = struct.unpack("<8I", mem.read_bytes(p_trap, 32))
    assert trap_words[0] != 0, f"{sm}: OOB idx=(1<<32)+5 failed to trigger BoundsTrap (trap_rec={trap_words})"

    # 2. In-bounds index (5) writes out[5] without trapping.
    mem2 = R.make_mem("nvidia")
    p_out2 = mem2.alloc(n * 4, struct.pack(f"<{n}I", *init_words), tag="out_ok")
    p_trap2 = mem2.alloc(64, b"\x00" * 64, tag="trap_ok")
    args2 = R.pack_slice(p_out2, n) + struct.pack("<Q", 5)
    R.run_bin("nvidia", cubin, "bounds64_k", (1, 1, 1), (32, 1, 1), mem2, args2, trap_addr=p_trap2, has_traps=True)
    got_ok = struct.unpack(f"<{n}I", mem2.read_bytes(p_out2, n * 4))
    assert got_ok[5] == 0x12345678, f"{sm}: in-bounds idx=5 did not write expected value (got 0x{got_ok[5]:x})"
    trap_words2 = struct.unpack("<8I", mem2.read_bytes(p_trap2, 32))
    assert trap_words2[0] == 0, f"{sm}: in-bounds idx=5 unexpectedly trapped (trap_rec={trap_words2})"

print("  ok: 64-bit BoundsTrap trapped on (1u64<<32)+5 and passed idx=5 on sm_61/70/89/90")
PY

gpu_summary
