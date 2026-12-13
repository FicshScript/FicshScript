#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
. "$ROOT/tests/gpu/gpu_env.sh"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
SRC="$ROOT/tests/gpu/perf_lds.fsc"

emit() {
    local mode="$1"
    shift
    "$FICSHC" "$@" --gpu=amd:gfx1101 --gpu-trap=fast \
        --debug-gpu=asm,verify --gpu-emit-only "--gpu-emit-dir=$WORK/$mode" \
        "$SRC" >"$WORK/$mode.log" 2>&1 || {
        cat "$WORK/$mode.log" >&2
        exit 1
    }
}
emit safe -O2 --gpu-sched=safe
emit default -O2
emit O3 -O3
emit Oz -Oz

python3 -I - "$WORK" <<'PY'
from pathlib import Path
import sys

work = Path(sys.argv[1])


def listing(mode, kernel):
    lines = (work / mode / (kernel + ".amd-gfx1101.s")).read_text().splitlines()
    ops = [line.split("//")[0].strip() for line in lines]
    reads = [i for i, op in enumerate(ops) if op.startswith("ds_load_b32 ")]
    # Both kernels have an initial checked read and two reads after a barrier.
    assert len(reads) == 3, (mode, kernel, reads)
    between = ops[reads[-2] + 1:reads[-1]]
    waits = sum("lgkmcnt" in op for op in ops)
    guards = sum(op.startswith("s_and_saveexec_b32 ") for op in ops)
    return between, guards, waits

for mode in ("safe", "Oz"):
    gap, _, _ = listing(mode, "pair_probe")
    assert any("lgkmcnt" in op for op in gap), (mode, "unexpected pairing", gap)

_, safe_guards, safe_waits = listing("safe", "pair_probe")
for mode in ("default", "O3"):
    gap, _, _ = listing(mode, "dependent")
    assert any("lgkmcnt" in op for op in gap), (mode, "missing dependent wait", gap)
    gap, guards, waits = listing(mode, "pair_probe")
    assert not gap, (mode, "expected consecutive independent LDS reads", gap)
    assert guards < safe_guards and waits < safe_waits, (mode, safe_guards, guards, safe_waits, waits)
    print(f"  ok: gfx1101 {mode} paired LDS reads, guards {safe_guards}->{guards}, waits {safe_waits}->{waits}")
PY

if gpu_tool llvm "simulate gfx1101 guarded LDS reads"; then
    python3 -I -B - "$ROOT/tools" "$WORK" "$SRC" <<'PY'
from pathlib import Path
import struct
import sys

sys.path.insert(0, sys.argv[1])
import sim_amd_hsaco as amd

work = Path(sys.argv[2])
fault_line = next(i for i, line in enumerate(Path(sys.argv[3]).read_text().splitlines(), 1)
                  if "let first = t[k]" in line)


def simulate(mode, kernel, n):
    mem = amd.SimMemory()
    out = mem.alloc(128, b'\xff' * 128, tag="out")
    trap = mem.alloc(128, tag="trap")
    args = struct.pack("<QQI4xQ", out, 32, n, trap)
    amd.run_kernel(str(work / mode / "pair_probe.hsaco"), kernel,
                   (1, 1, 1), (32, 1, 1), mem, args, check_waits=True)
    data = struct.unpack("<32I", mem.read_bytes(out, 128))
    record = tuple(mem.read_u(trap + offset, 4) for offset in (0, 4, 12))
    if kernel == "dependent":
        expected = tuple((i ^ 1) + 3 + (n ^ 1) for i in range(32))
        fault = False
    else:
        # The broadcast makes a missing zero select observable to surviving lanes.
        fault = n == 32
        total = sum(i + 1 + (i + 3) * 11 for i in range(32) if not (fault and i % 2))
        expected = tuple(0xffffffff if fault and i % 2 else total + i + 1 for i in range(32))
    assert record == ((2, 1, fault_line) if fault else (0, 0, 0)), (mode, kernel, n, record)
    assert data == expected, (mode, kernel, n, data, expected)


for mode in ("safe", "default", "O3"):
    simulate(mode, "pair_probe", 0)
    simulate(mode, "pair_probe", 32)
    simulate(mode, "dependent", 6)
print("  ok: gfx1101 LDS waits, dependent indexing, fault record and poisoned lanes")
PY
fi

gpu_summary
