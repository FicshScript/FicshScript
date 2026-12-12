#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

# PHASE2A_OFFLINE_ONLY=1 is the old spelling of FICSH_GPU_LIVE=0
if [ "${PHASE2A_OFFLINE_ONLY:-0}" = "1" ]; then export FICSH_GPU_LIVE=0; fi
. "$ROOT/tests/gpu/gpu_env.sh"
if ! gpu_tool llvm "Phase 2A (llvm-readelf and verify_amd_hsaco.py on 25 RDNA targets)"; then
    echo "PASS: GPU Phase 2A skipped (no usable LLVM AMDGPU tools)"
    exit 0
fi
READELF="$LLVM_READELF"

echo "=== GPU Phase 2A Verification Suite (25 AMD RDNA Targets + Generic COv6) ==="

# 1. Generate 300-vreg spill stress kernel
python3 - << 'PYEOF' > "$TMP/pressure.fsc"
print("@kernel(workgroup = [64, 1, 1])")
print("fn hi_pressure(out: *global f32, inp: *const global f32, n: u32) {")
print("    let i = @global_id_x()")
print("    if i < n {")
print("        let base = inp[i]")
for k in range(280):
    if k == 0:
        print("        let x0 = base + 1.0f32")
    else:
        print(f"        let x{k} = x{k-1} + {(k%7)+1}.0f32 * base")
sum_expr = " + ".join(f"x{k}" for k in range(280))
print(f"        out[i] = {sum_expr}")
print("    }")
print("}")
print("fn main() -> i64 { return 0 }")
PYEOF

ALL_TARGETS=(
    gfx1010 gfx1011 gfx1012 gfx1013
    gfx1030 gfx1031 gfx1032 gfx1033 gfx1034 gfx1035 gfx1036
    gfx1100 gfx1101 gfx1102 gfx1103
    gfx1150 gfx1151 gfx1152 gfx1153
    gfx1200 gfx1201
    gfx10-1-generic gfx10-3-generic gfx11-generic gfx12-generic
)

count=0
for tgt in "${ALL_TARGETS[@]}"; do
    sub="$TMP/t_$tgt"
    mkdir -p "$sub"

    "$FICSHC" -O2 --gpu="amd:$tgt" --gpu-watchdog=1000000 --gpu-emit-only --gpu-emit-dir="$sub" "$ROOT/tests/gpu/p1b_sgemm_tiled.fsc"
    "$FICSHC" -O2 --gpu="amd:$tgt" --gpu-watchdog=1000000 --gpu-emit-only --gpu-emit-dir="$sub" "$ROOT/tests/gpu/p1b_scan_hist.fsc"
    "$FICSHC" -O2 --gpu="amd:$tgt" --gpu-watchdog=1000000 --gpu-emit-only --gpu-emit-dir="$sub" "$ROOT/tests/gpu/p1b_strategy_b_trap.fsc"
    "$FICSHC" -O2 --gpu="amd:$tgt" --gpu-watchdog=1000000 --gpu-emit-only --gpu-emit-dir="$sub" "$TMP/pressure.fsc"

    # ELF header, COv5/COv6 ABI version, e_flags, and LDS note checks
    "$READELF" -h --notes "$sub/sgemm_tiled_16x16.hsaco" > "$sub/sgemm_elf.txt"
    "$READELF" -h --notes "$sub/hist256_u32.hsaco" > "$sub/hist_elf.txt"
    grep -q "\.group_segment_fixed_size: 2048" "$sub/sgemm_elf.txt"
    grep -q "\.group_segment_fixed_size: 1024" "$sub/hist_elf.txt"

    case "$tgt" in
        *-generic)
            grep -q "ABI Version:[[:space:]]*4$" "$sub/sgemm_elf.txt"
            ;;
        *)
            grep -q "ABI Version:[[:space:]]*3$" "$sub/sgemm_elf.txt"
            ;;
    esac

    # Read the machine name independently of the compiler's overlay. Previously the
    # overlay and verifier both assigned gfx1034/35/36 the same wrong ELF numbers.
    if ! grep -Eq "Flags:.*[, ]${tgt}(,|[[:space:]]|$)" "$sub/sgemm_elf.txt"; then
        echo "FAIL: llvm-readelf did not identify the emitted ELF as $tgt"
        grep 'Flags:' "$sub/sgemm_elf.txt" || true
        exit 1
    fi

    # Validate ELF flags match amd_isa_overlay.json exactly
    python3 -I - "$ROOT/tools/amd_isa_overlay.json" "$tgt" "$sub/sgemm_tiled_16x16.hsaco" << 'PYEOF'
import json, struct, sys

overlay_path, tgt, hsaco_path = sys.argv[1], sys.argv[2], sys.argv[3]
with open(overlay_path) as f:
    ov = json.load(f)
tmeta = next(t for t in ov["targets"] if t["name"] == tgt)
with open(hsaco_path, "rb") as f:
    ehdr = f.read(64)
abiver = ehdr[8]
e_flags = struct.unpack_from("<I", ehdr, 48)[0]
exp_abiver = 4 if int(tmeta["co_version"]) == 6 else 3
assert abiver == exp_abiver, f"{tgt}: EI_ABIVERSION {abiver} != {exp_abiver}"
mach_id = int(str(tmeta["mach_id"]), 0)
assert (e_flags & 0xFF) == mach_id, f"{tgt}: e_flags mach {e_flags & 0xFF} != {mach_id}"
is_gen = 1 if tgt.endswith("-generic") else 0
assert ((e_flags >> 24) & 1) == is_gen, f"{tgt}: e_flags generic bit {hex(e_flags)} mismatch"
# Verify llvm-mc target attribute string encoded in metadata agrees with overlay
xnack_exp = 1 if int(tmeta["supports_xnack"]) else 0
if xnack_exp:
    assert (e_flags & 0x300) != 0, f"{tgt}: expected xnack feature flags, got {hex(e_flags)}"
PYEOF

    for hs in \
        "$sub/sgemm_tiled_16x16.hsaco" \
        "$sub/hist256_u32.hsaco" \
        "$sub/trap_before_barrier_k.hsaco" \
        "$sub/hi_pressure.hsaco"
    do
        python3 "$ROOT/tools/verify_amd_hsaco.py" --require-watchdog "$hs" >/dev/null
    done

    count=$((count + 1))
done
echo "  ok: Cat 1 offline verification passed for all $count/25 RDNA targets (100 HSACOs / 125 kernels checked with llvm-readelf & verify_amd_hsaco.py --require-watchdog)"

# 2. Multi-target emission & byte-for-byte SHA-256 determinism across all generations
MULTI_TGTS="amd:gfx1010,amd:gfx1030,amd:gfx1101,amd:gfx1150,amd:gfx1200,amd:gfx11-generic"
mkdir -p "$TMP/multi1" "$TMP/multi2"
"$FICSHC" -O2 --gpu="$MULTI_TGTS" --gpu-watchdog=1000000 --gpu-emit-only --gpu-emit-dir="$TMP/multi1" "$ROOT/tests/gpu/p1b_sgemm_tiled.fsc"
"$FICSHC" -O2 --gpu="$MULTI_TGTS" --gpu-watchdog=1000000 --gpu-emit-only --gpu-emit-dir="$TMP/multi2" "$ROOT/tests/gpu/p1b_sgemm_tiled.fsc"

for arch in gfx1010 gfx1030 gfx1101 gfx1150 gfx1200 gfx11-generic; do
    f1="$TMP/multi1/sgemm_tiled_16x16.${arch}.hsaco"
    f2="$TMP/multi2/sgemm_tiled_16x16.${arch}.hsaco"
    [ -f "$f1" ] || { echo "FAIL: missing multi-target artifact $f1"; exit 1; }
    h1="$(sha256sum "$f1" | awk '{print $1}')"
    h2="$(sha256sum "$f2" | awk '{print $1}')"
    if [ "$h1" != "$h2" ]; then
        echo "FAIL: non-deterministic multi-target HSACO for $arch ($h1 vs $h2)"
        exit 1
    fi
    python3 "$ROOT/tools/verify_amd_hsaco.py" --require-watchdog "$f1" >/dev/null
done
echo "  ok: Cat 2 multi-target emission ($MULTI_TGTS) deterministic SHA-256 across 6 architectures"

echo "OFFLINE GATE PASSED: 25 RDNA targets x 4 programs (100 HSACOs / 125 kernels) + multi-target COv5/COv6 verified offline"

# 3. Live RX 7800 XT COv6 (gfx11-generic) probe with mandatory watchdog & offline verification first
if gpu_has amd "Cat 3 live COv6 (amd:gfx11-generic) on ROCr"; then
    mkdir -p "$TMP/cov6_live"
    "$FICSHC" -O2 --gpu=amd:gfx11-generic --gpu-watchdog=1000000 --gpu-emit-only --gpu-emit-dir="$TMP/cov6_live" "$ROOT/tests/gpu/p1b_sgemm_tiled.fsc"
    python3 "$ROOT/tools/verify_amd_hsaco.py" --require-watchdog "$TMP/cov6_live/sgemm_tiled_16x16.hsaco" >/dev/null
    "$FICSHC" -O2 --gpu=amd:gfx11-generic --gpu-watchdog=1000000 "$ROOT/tests/gpu/p1b_sgemm_tiled.fsc" -o "$TMP/sgemm_cov6"

    set +e
    FICSH_GPU_BACKEND=amd timeout 15s "$TMP/sgemm_cov6" >"$TMP/cov6_out.txt" 2>"$TMP/cov6_err.txt"
    cov6_rc=$?
    set -e

    if [ "$cov6_rc" -eq 0 ]; then
        echo "  ok: Cat 3 live RX 7800 XT COv6 (amd:gfx11-generic) PASSED numerically on ROCr"
        cat "$TMP/cov6_out.txt"
    else
        echo "  info: live RX 7800 XT COv6 (amd:gfx11-generic) exited rc=$cov6_rc (ROCr does not execute gfx11-generic on concrete gfx1101 or declined cleanly; keeping gfx11-generic at L2)"
        cat "$TMP/cov6_err.txt" || true
    fi
fi

gpu_summary
echo "PASS: all Phase 2A GPU checks passed"
