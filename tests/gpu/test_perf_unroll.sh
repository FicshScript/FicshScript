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
SGEMM="$ROOT/tests/gpu/p1b_sgemm_tiled.fsc"
CORRELATE="$ROOT/tests/gpu/perf_unroll.fsc"
KERNEL=sgemm_tiled_16x16

emit() {
    local case_name="$1" target="$2" level="$3" src="$4"
    shift 4
    local dir="$WORK/$case_name"
    mkdir -p "$dir"
    "$FICSHC" "$level" "--gpu=$target" --debug-gpu=asm --debug-gpu=report \
        --gpu-emit-only "--gpu-emit-dir=$dir" "$@" "$src" >"$dir/report" 2>&1 || {
        cat "$dir/report" >&2
        exit 1
    }
}

check_linear_dot() {
    local case_name="$1" kernel="$2"
    local listing="$WORK/$case_name/$kernel.amd-gfx1101.s"
    # Count FP32 operations and disallow a control-flow edge between the first
    # multiply and the final add, including zero-displacement jumps.
    awk '
        $1 ~ /^v_mul_f32(_|$)/ { multiplies++ }
        $1 ~ /^v_add_f32(_|$)/ { adds++; branches_between = branches }
        multiplies && $1 ~ /^s_(c)?branch/ { branches++ }
        END {
            if (multiplies != 16 || adds != 16 || branches_between) {
                printf "FAIL: %s: expected 16 linear FP32 multiply/add pairs, got %d multiplies, %d adds, %d intervening branches\n", FILENAME, multiplies, adds, branches_between
                exit 1
            }
        }
    ' "$listing"
    if ! grep -Eq "^\[gpu-be\] fn $kernel arch=gfx1101 .* scratch=0 spills=0 " "$WORK/$case_name/report"; then
        echo "FAIL: $kernel: expected scratch-free gfx1101 code"
        exit 1
    fi
}

check_sgemm_lds_addresses() {
    local case_name="$1"
    local listing="$WORK/$case_name/$KERNEL.amd-gfx1101.s"
    awk -v kernel="$KERNEL" '
        $2 == "fn" && $3 == kernel && $4 == "arch=gfx1101" && $5 ~ /^vgprs=[0-9]+$/ {
            split($5, field, "=")
            vgprs = field[2] + 0
        }
        END {
            if (vgprs == 0 || vgprs > 64) {
                printf "FAIL: %s: expected at most 64 VGPRs, got %d\n", kernel, vgprs
                exit 1
            }
        }
    ' "$WORK/$case_name/report"
    # A row of 16 FP32 elements is 64 bytes. Allow instruction selection
    # changes while requiring substantial progress on folding the column walk.
    awk '
        $1 ~ /^ds_(load|read)_b32$/ {
            for (i = 2; i <= NF && $i != "//"; i++) {
                if ($i !~ /^offset:[0-9]+$/) continue
                split($i, field, ":")
                offset = field[2] + 0
                if (offset >= 64 && offset <= 960 && offset % 64 == 0) rows[offset] = 1
            }
        }
        END {
            if (length(rows) < 8) {
                printf "FAIL: %s: expected at least 8 distinct folded LDS row offsets, got %d\n", FILENAME, length(rows)
                exit 1
            }
        }
    ' "$listing"
}

check_sgemm_lds_pairs() {
    local case_name="$1"
    local listing="$WORK/$case_name/$KERNEL.amd-gfx1101.s"
    # Count nonoverlapping pairs with no register dependency between loads.
    awk -v case_name="$case_name" '
        $1 ~ /^ds_(load|read)_b32$/ {
            dst = $2
            sub(/,$/, "", dst)
            addr = $3
            if (prev_dst != "" && prev_dst != dst && prev_dst != addr && prev_addr != dst) {
                pairs++
                prev_dst = ""
            } else {
                prev_dst = dst
                prev_addr = addr
            }
            next
        }
        { prev_dst = "" }
        END {
            if (pairs < 8) {
                printf "FAIL: %s: expected at least 8 independent adjacent LDS load pairs, got %d\n", case_name, pairs
                exit 1
            }
        }
    ' "$listing"
}

check_rolled() {
    local case_name="$1" kernel="$2"
    if ! grep -Eq "^\[gpu-opt\] fn $kernel .* unrolled=0 " "$WORK/$case_name/report"; then
        echo "FAIL: $case_name $kernel: expected the loop to remain rolled"
        cat "$WORK/$case_name/report" >&2
        exit 1
    fi
}

emit sgemm amd:gfx1101 -O2 "$SGEMM"
check_linear_dot sgemm "$KERNEL"
emit sgemm_o3 amd:gfx1101 -O3 "$SGEMM"
check_linear_dot sgemm_o3 "$KERNEL"
check_sgemm_lds_addresses sgemm
check_sgemm_lds_addresses sgemm_o3
echo "  ok: gfx1101 SGEMM folds LDS row offsets within a 64-VGPR budget at -O2/-O3"
emit sgemm_watchdog amd:gfx1101 -O2 "$SGEMM" --gpu-watchdog=50000000
check_sgemm_lds_pairs sgemm
check_sgemm_lds_pairs sgemm_watchdog
echo "  ok: gfx1101 SGEMM pairs independent LDS loads with the default and 50000000 watchdog limits"

emit correlate amd:gfx1101 -O2 "$CORRELATE"
check_linear_dot correlate correlate
echo "  ok: gfx1101 SGEMM (-O2/-O3) and correlation emit 16 straight-line FP32 multiply/add pairs without spills"

# Two LDS reads and one FP32 multiply/add are insufficient. The first variant
# feeds the loop-carried value into the multiply, and the second branches
# around the accumulator update for one subgroup of lanes.
sed 's/sum + samples\[y\]\[i\] \* weights\[i\]\[x\]/(sum * samples[y][i]) + weights[i][x]/' \
    "$CORRELATE" >"$WORK/recurrence.fsc"
sed 's/sum = sum + samples\[y\]\[i\] \* weights\[i\]\[x\]/if i != x { & }/' \
    "$CORRELATE" >"$WORK/conditional.fsc"
for case_name in recurrence conditional; do
    emit "$case_name" amd:gfx1101 -O2 "$WORK/$case_name.fsc"
    check_rolled "$case_name" correlate
done
echo "  ok: non-dot recurrence and conditional dot stay rolled on gfx1101"

for level in -O1 -Os -Oz; do
    emit "${level#-}" amd:gfx1101 "$level" "$SGEMM"
    check_rolled "${level#-}" "$KERNEL"
done
emit other_amd amd:gfx942 -O2 "$SGEMM"
check_rolled other_amd "$KERNEL"
emit nvidia nvidia:sm_89 -O2 "$SGEMM"
check_rolled nvidia "$KERNEL"
emit mixed amd:gfx1101,vulkan:1.4 -O2 "$SGEMM"
check_rolled mixed "$KERNEL"
emit mixed_vk_first vulkan:1.4,amd:gfx1101 -O2 "$SGEMM"
check_rolled mixed_vk_first "$KERNEL"
cmp "$WORK/mixed_vk_first/$KERNEL.spv" "$WORK/mixed/$KERNEL.spv"
echo "  ok: -O1/-Os/-Oz, gfx942, NVIDIA and mixed-backend builds stay rolled regardless of target order"

emit vulkan vulkan:1.4 -O2 "$SGEMM"
emit vk_versions vulkan:1.3,vulkan:1.4 -O2 "$SGEMM" --gpu-watchdog=8
cmp "$WORK/vulkan/$KERNEL.spv" "$WORK/vk_versions/$KERNEL.vk14.spv"
emit vk_size vulkan:1.4 -Os "$SGEMM"
check_rolled vk_size "$KERNEL"
emit vk_checked vulkan:1.4 -O2 "$SGEMM" --no-proof-elision
check_rolled vk_checked "$KERNEL"
if gpu_tool spirv "Vulkan guarded dot products"; then
    emit vk_corr vulkan:1.3 -O3 "$CORRELATE"
    python3 -I - "$WORK/vulkan/$KERNEL.spv" "$WORK/vk_corr/correlate.spv" "$WORK/vk_checked/$KERNEL.spv" <<'PY'
import subprocess
import sys


def tile(path):
    module = subprocess.check_output(["spirv-dis", path], text=True)
    before, body, after = module.split("OpControlBarrier")
    assert "OpAtomicCompareExchange" in before and "OpAtomicCompareExchange" in after, path
    return body


for path in sys.argv[1:3]:
    body = tile(path)
    assert body.count("OpBranchConditional") == 1 and "OpLoopMerge" not in body, path
    assert body.count("OpFMul") == body.count("OpFAdd") == 16, path
    phis = [line for line in body.splitlines() if "OpPhi %float " in line]
    assert len(phis) == 32 and all("%float_0 " in line for line in phis), path
assert "OpAtomicCompareExchange" in tile(sys.argv[3]), "lost explicit tile bounds checks"
print("  ok: Vulkan SGEMM and correlation share one guard across 32 zero-on-fault reads")
PY
fi

# An out-of-range A read poisons one lane before the dot. It must still
# reach both barriers, and the original index and length must be reported.
sed 's/let na = m \* k$/let na = m * k - 1/' "$SGEMM" >"$WORK/short.fsc"
for be in vulkan lavapipe; do
    if gpu_has "$be" "Vulkan guarded SGEMM on $be"; then
        for src in "$SGEMM" "$WORK/short.fsc"; do
            bin="$WORK/$(basename "$src" .fsc)"
            if [ ! -x "$bin" ]; then
                "$FICSHC" -O2 -I "$ROOT" --gpu=vulkan:1.4,vulkan:1.3,vulkan:1.0 "$src" -o "$bin"
            fi
            rc=0
            FICSH_GPU_BACKEND="$be" FICSH_GPU_VK_VALIDATE="${GPU_HAVE_VK_VALIDATE:-0}" \
                timeout 30 "$bin" 67 >"$bin.out" 2>"$bin.err" || rc=$?
            gpu_vk_val_clean "$be guarded dot" "$bin.out" "$bin.err"
            if [ "$src" = "$SGEMM" ]; then
                test "$rc" = 0 && grep -q "PASS sgemm_tiled backend=$be" "$bin.out" || {
                    cat "$bin.out" "$bin.err" >&2; exit 1
                }
            else
                test "$rc" = 134 && grep -q 'kind=1 .*idx=4095 len=4095 ' "$bin.err" || {
                    cat "$bin.out" "$bin.err" >&2; exit 1
                }
            fi
        done
        echo "  ok: $be guarded SGEMM, partial tiles and a fault before the first barrier"
    fi
done

if gpu_tool llvm "simulate unrolled gfx1101 SGEMM"; then
    python3 -I - "$ROOT/tools" "$WORK/sgemm/$KERNEL.hsaco" "$KERNEL" <<'PY'
import struct
import sys

sys.path.insert(0, sys.argv[1])
from sim_amd_hsaco import SimMemory, run_kernel


def floats(values):
    return struct.pack(f"<{len(values)}f", *values)


def f32(value):
    return struct.unpack("<f", struct.pack("<f", value))[0]


# Both output dimensions are partial tiles and the inner dimension spans two
# tiles. Vary rows and columns independently. The first output also exposes
# reassociation where the FP32 sum rounds away the middle addend.
m, n, k = 13, 15, 19
a = [((31 * row + 7 * p + 3) % 17 - 8) / 8 for row in range(m) for p in range(k)]
b = [((11 * p + 5 * col + 1) % 19 - 9) / 8 for p in range(k) for col in range(n)]
a[:3] = [1.0, 1.0, 1.0]
b[0], b[n], b[2 * n] = 2**24, 1.0, -(2**24)
expected = []
for row in range(m):
    for col in range(n):
        total = 0.0
        for p in range(k):
            product = f32(a[row * k + p] * b[p * n + col])
            total = f32(total + product)
        expected.append(total)

mem = SimMemory()
a_bytes, b_bytes = floats(a), floats(b)
sentinel = b"\xff" * 64
c_addr = mem.alloc(4 * m * n + len(sentinel), b"\xff" * (4 * m * n) + sentinel, tag="C")
a_addr = mem.alloc(len(a_bytes), a_bytes, tag="A")
b_addr = mem.alloc(len(b_bytes), b_bytes, tag="B")
trap = mem.alloc(128, tag="trap")
args = struct.pack("<6Q3I4xQ", c_addr, m * n, a_addr, m * k, b_addr, k * n, m, n, k, trap)
run_kernel(sys.argv[2], sys.argv[3], (1, 1, 1), (16, 16, 1), mem, args, check_waits=True)
actual = struct.unpack(f"<{m * n}f", mem.read_bytes(c_addr, 4 * m * n))
for i, (got, want) in enumerate(zip(actual, expected)):
    assert got == want, f"SGEMM output {divmod(i, n)}: got {got}, expected {want}"
assert mem.read_bytes(trap, 128) == bytes(128), "unexpected bounds trap"
assert mem.read_bytes(c_addr + 4 * m * n, len(sentinel)) == sentinel, "wrote beyond C"
assert mem.read_bytes(a_addr, len(a_bytes)) == a_bytes, "modified A"
assert mem.read_bytes(b_addr, len(b_bytes)) == b_bytes, "modified B"
print("  ok: gfx1101 ISA simulation matches sequential FP32 SGEMM on a 13x19 by 19x15 partial tile")
PY

    # Count every executed loop header, including the final failed tests.
    for limit in 8 18 19 36 37; do
        dir="$WORK/watchdog-$limit"
        mkdir -p "$dir"
        "$FICSHC" -O2 --gpu=amd:gfx1101 "--gpu-watchdog=$limit" --gpu-emit-only \
            "--gpu-emit-dir=$dir" "$SGEMM"
    done
    python3 -I - "$ROOT/tools" "$WORK" "$KERNEL" <<'PY'
from pathlib import Path
import struct
import sys

sys.path.insert(0, sys.argv[1])
from sim_amd_hsaco import SimMemory, run_kernel

work, kernel = Path(sys.argv[2]), sys.argv[3]
sentinel = b"\xff" * 4
for k, limit in ((1, 8), (1, 18), (1, 19), (19, 36), (19, 37)):
    mem = SimMemory()
    out = mem.alloc(4, sentinel, tag="C")
    values = struct.pack("<f", 1.0) * k
    a = mem.alloc(len(values), values, tag="A")
    b = mem.alloc(len(values), values, tag="B")
    trap = mem.alloc(128, tag="trap")
    args = struct.pack("<6Q3I4xQ", out, 1, a, k, b, k, 1, 1, k, trap)
    hsaco = work / f"watchdog-{limit}" / f"{kernel}.hsaco"
    run_kernel(str(hsaco), kernel, (1, 1, 1), (16, 16, 1), mem, args, check_waits=True)

    # One outer exit header, plus one outer and 17 inner headers per tile.
    if limit < 1 + 18 * ((k + 15) // 16):
        expected_record = (2, 6, 0, 0, 0, 0, 0, 0, limit, limit)
        expected_output = sentinel
    else:
        expected_record = (0,) * 10
        expected_output = struct.pack("<f", float(k))
    record = struct.unpack("<8I2Q", mem.read_bytes(trap, 48))
    assert record == expected_record, f"K={k} watchdog={limit}: got trap record {record}, expected {expected_record}"
    assert mem.read_bytes(out, 4) == expected_output, f"K={k} watchdog={limit}: unexpected output"
print("  ok: gfx1101 SGEMM watchdog preserves exact one- and two-tile trap boundaries")
PY
fi

gpu_summary
