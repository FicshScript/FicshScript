#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# AMD-P0 regression test: f64 SAXPY on CDNA (wave64) must not mis-schedule 64-bit SGPR pairs.

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
. "$ROOT/tests/gpu/gpu_env.sh"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

SRC="$WORK/f64_saxpy.fsc"
cat > "$SRC" << 'EOF'
import std.gpu

@kernel(workgroup = [64, 1, 1])
fn sx64(y: []global f64, x: []const global f64, alpha: f64, n: u32) {
    let i = @global_id_x()
    if i < n {
        y[i] = alpha * x[i] + y[i]
    }
}

fn main() -> i64 { return 0 }
EOF

python3 -I - "$ROOT/tools" "$FICSHC" "$SRC" "$WORK" << 'PY'
import glob, os, struct, subprocess, sys
tools, ficshc, src, work = sys.argv[1:5]
sys.path.insert(0, tools)
import run_gpu_isa_sim as R
import sim_amd_hsaco as S

for t in ("gfx908", "gfx90a", "gfx942", "gfx950"):
    out = os.path.join(work, t)
    os.makedirs(out)
    cp = subprocess.run(
        [ficshc, "-O2", f"--gpu=amd:{t}", "--gpu-emit-only", f"--gpu-emit-dir={out}", src],
        capture_output=True, text=True,
    )
    if cp.returncode != 0:
        print(f"FAIL: compile {t}: {cp.stderr}", file=sys.stderr)
        sys.exit(1)
    h = sorted(glob.glob(os.path.join(out, "*.hsaco")))[0]
    mem = S.SimMemory()
    n = 64
    p_trap = mem.alloc(64, tag="trap")
    px = mem.alloc(n * 8, struct.pack(f"<{n}d", *[float(i) for i in range(n)]), tag="x")
    py = mem.alloc(n * 8, struct.pack(f"<{n}d", *[1.0] * n), tag="y")
    args = R.pack_slice(py, n) + R.pack_slice(px, n) + struct.pack("<dI", 2.0, n)
    R.run_bin("amd", h, "sx64", (1, 1, 1), (64, 1, 1), mem, args, trap_addr=p_trap, has_traps=True)
    got = struct.unpack(f"<{n}d", mem.read_bytes(py, n * 8))
    bad = sum(1 for i in range(n) if got[i] != 2.0 * i + 1.0)
    if bad != 0:
        print(f"FAIL: {t} bad={bad} sample={got[:3]}", file=sys.stderr)
        sys.exit(1)
print("  ok: CDNA f64 SAXPY passed on gfx908, gfx90a, gfx942, gfx950")
PY

if [ "${GPU_TOOL_LLVM:-0}" = "1" ]; then
    for t in gfx908 gfx90a gfx942 gfx950; do
        python3 -I "$ROOT/tools/verify_amd_hsaco.py" --mcpu "$t" "$WORK/$t"/*.hsaco >/dev/null
    done
    echo "  ok: verify_amd_hsaco passed on all 4 CDNA targets"
else
    gpu_skip tools "verify_amd_hsaco CDNA f64" "LLVM 20+ tools missing" || true
fi

gpu_summary
