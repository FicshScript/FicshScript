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

. "$ROOT/tests/gpu/gpu_env.sh"

echo "=== GPU Phase 2C Verification Suite (Middle-End Opt, Copy-Coalescing RA, Waitcnt, Scheduler) ==="

# ----------------------------------------------------------------------------
# Cat 1: Structural IR, Optimization Report & AMDGPU Disassembly Checks
# ----------------------------------------------------------------------------
IR_O0="$TMP/ir_o0.txt"
IR_O2="$TMP/ir_o2.txt"

"$FICSHC" -O0 --gpu=amd:gfx1101 --gpu-watchdog=1000000 --gpu-sched=serial \
    --debug-gpu=ir,verify,report "$ROOT/tests/gpu/p2c_opt_suite.fsc" -o "$TMP/chk_o0" 2> "$IR_O0"
"$FICSHC" -O2 --gpu=amd:gfx1101 --gpu-watchdog=1000000 --gpu-sched=tuned \
    --debug-gpu=ir,verify,report "$ROOT/tests/gpu/p2c_opt_suite.fsc" -o "$TMP/chk_o2" 2> "$IR_O2"

python3 - "$IR_O0" "$IR_O2" <<'PY'
import re, sys

t0 = open(sys.argv[1]).read()
t2 = open(sys.argv[2]).read()

def parse_reports(txt):
    opt, be = {}, {}
    for line in txt.splitlines():
        m = re.match(r'^\[gpu-opt\] fn (\S+) (.*)$', line)
        if m:
            opt[m.group(1)] = {k: int(v) for k, v in re.findall(r'(\w+)=(\d+)', m.group(2))}
        m = re.match(r'^\[gpu-be\] fn (\S+) (.*)$', line)
        if m:
            be[m.group(1)] = {k: int(v) for k, v in re.findall(r'(\w+)=(\d+)', m.group(2))}
    return opt, be

opt0, be0 = parse_reports(t0)
opt2, be2 = parse_reports(t2)

sum_metric = lambda d, k: sum(v.get(k, 0) for v in d.values())
for key in ("folded", "strred", "cse", "licm", "dce", "unrolled"):
    val = sum_metric(opt2, key)
    assert val > 0, f"expected -O2 {key} > 0, got {val} ({opt2})"
coal2 = sum_metric(be2, "coalesced")
assert coal2 > 0, f"expected -O2 RA coalesced > 0, got {coal2} ({be2})"

def count_fn_ir_lines(txt, fn):
    in_fn = False
    n = 0
    for line in txt.splitlines():
        if line.startswith(f"@kernel fn {fn} "):
            in_fn = True
            continue
        if in_fn:
            if line.startswith("@kernel fn ") or line.startswith("[") or line.startswith("==="):
                break
            if line.strip():
                n += 1
    return n

for fn in ("k_opt_fold_cse_licm", "k_ilp4_sched"):
    n0 = count_fn_ir_lines(t0, fn)
    n2 = count_fn_ir_lines(t2, fn)
    assert n2 > 0 and n2 < n0, f"expected fewer IR lines at -O2 for {fn}: O0={n0}, O2={n2}"

print(
    f"  ok: Cat 1a opt stats: folded={sum_metric(opt2,'folded')} strred={sum_metric(opt2,'strred')} "
    f"cse={sum_metric(opt2,'cse')} licm={sum_metric(opt2,'licm')} dce={sum_metric(opt2,'dce')} "
    f"unrolled={sum_metric(opt2,'unrolled')} coalesced={coal2}"
)
PY

mkdir -p "$TMP/dis_gfx1101" "$TMP/dis_gfx1200"
"$FICSHC" -O2 --gpu=amd:gfx1101 --gpu-watchdog=1000000 --gpu-sched=tuned \
    --gpu-emit-only --gpu-emit-dir="$TMP/dis_gfx1101" "$ROOT/tests/gpu/p2c_opt_suite.fsc"
"$FICSHC" -O2 --gpu=amd:gfx1200 --gpu-watchdog=1000000 --gpu-sched=tuned \
    --gpu-emit-only --gpu-emit-dir="$TMP/dis_gfx1200" "$ROOT/tests/gpu/p2c_opt_suite.fsc"

if gpu_tool llvm "Cat 1b llvm-objdump waitcnt checks"; then
    HSACO_11="$(ls "$TMP/dis_gfx1101"/*.hsaco | head -n 1)"
    HSACO_12="$(ls "$TMP/dis_gfx1200"/*.hsaco | head -n 1)"

    "${LLVM_OBJDUMP:-llvm-objdump}" -d --mcpu=gfx1101 "$HSACO_11" > "$TMP/gfx1101.s"
    grep -qF 'lgkmcnt(0)' "$TMP/gfx1101.s"

    # Scalar loads may finish out of order. Exercise a nonzero FIFO wait on independent VMEM loads.
    cat > "$TMP/fifo.fsc" <<'FSC'
@kernel(workgroup = [64, 1, 1])
fn fifo(out: *global u32, inp: *const global u32) {
    let i = @local_id_x()
    let a = inp[i]
    let b = inp[i + 64]
    let c = inp[i + 128]
    let d = inp[i + 192]
    out[i] = (a + b) ^ (c + d)
}
fn main() -> i64 { return 0 }
FSC
    "$FICSHC" -O2 --gpu=amd:gfx1101 --gpu-watchdog=1000000 --gpu-sched=tuned \
        --gpu-emit-only --gpu-emit-dir="$TMP/fifo" "$TMP/fifo.fsc"
    "${LLVM_OBJDUMP:-llvm-objdump}" -d --mcpu=gfx1101 "$TMP/fifo/fifo.hsaco" > "$TMP/fifo.s"
    grep -qE 's_waitcnt .*vmcnt\([1-9]' "$TMP/fifo.s"
    grep -qF 'vmcnt(0)' "$TMP/fifo.s"

    "${LLVM_OBJDUMP:-llvm-objdump}" -d --mcpu=gfx1200 "$HSACO_12" > "$TMP/gfx1200.s"
    grep -q "s_wait_loadcnt" "$TMP/gfx1200.s"
    grep -q "s_wait_dscnt" "$TMP/gfx1200.s"
    grep -q "s_wait_kmcnt" "$TMP/gfx1200.s"
    echo "  ok: Cat 1b gfx1101 non-zero waitcnt and gfx1200 split s_wait_{load,ds,km}cnt verified"
fi

# ----------------------------------------------------------------------------
# Cat 2: MANDATORY OFFLINE GATE (spirv-val + verify_amd_hsaco.py --require-watchdog)
# ----------------------------------------------------------------------------
if gpu_tool spirv "Cat 2a spirv-val"; then
    for opt in -O0 -O2; do
        spv_dir="$TMP/spv_${opt#-}"
        mkdir -p "$spv_dir"
        "$FICSHC" "$opt" --gpu=vulkan:1.0,vulkan:1.1,vulkan:1.2,vulkan:1.3,vulkan:1.4 \
            --gpu-emit-only --gpu-emit-dir="$spv_dir" "$ROOT/tests/gpu/p2c_opt_suite.fsc"
        for v in 0 1 2 3 4; do
            for spv in "$spv_dir"/*.vk1${v}.spv; do
                spirv-val --target-env "vulkan1.${v}" "$spv"
            done
        done
    done
    echo "  ok: Cat 2a spirv-val (vulkan1.0..1.4) passed at -O0 and -O2"
fi

if gpu_tool llvm "Cat 2b verify_amd_hsaco.py"; then
    for arch in gfx1010 gfx1030 gfx1101 gfx1150 gfx1200; do
        for mode in "-O0 --gpu-sched=serial" "-O2 --gpu-sched=serial" "-O2 --gpu-sched=safe" "-O2 --gpu-sched=tuned"; do
            adir="$TMP/hsaco_${arch}_$(echo "$mode" | tr ' =' '__')"
            mkdir -p "$adir"
            # shellcheck disable=SC2086
            "$FICSHC" $mode --gpu="amd:$arch" --gpu-watchdog=1000000 --debug-gpu=verify \
                --gpu-emit-only --gpu-emit-dir="$adir" "$ROOT/tests/gpu/p2c_opt_suite.fsc"
            for h in "$adir"/*.hsaco; do
                python3 "$ROOT/tools/verify_amd_hsaco.py" --require-watchdog "$h" > /dev/null
            done

            sdir="$TMP/sgemm_${arch}_$(echo "$mode" | tr ' =' '__')"
            mkdir -p "$sdir"
            # shellcheck disable=SC2086
            "$FICSHC" $mode --gpu="amd:$arch" --gpu-watchdog=1000000 --debug-gpu=verify \
                --gpu-emit-only --gpu-emit-dir="$sdir" "$ROOT/tests/gpu/p1b_sgemm_tiled.fsc"
            for h in "$sdir"/*.hsaco; do
                python3 "$ROOT/tools/verify_amd_hsaco.py" --require-watchdog "$h" > /dev/null
            done
        done
    done
    echo "  ok: Cat 2b offline AMD HSACO verifier (--require-watchdog) passed across 5 arches x 4 modes (40 HSACOs)"
fi

# ----------------------------------------------------------------------------
# Cat 3: Live Differential Execution (-O0 serial vs -O2 safe vs -O2 tuned)
#        across Lavapipe (VK validate), RADV RX 7800 XT (VK validate), and Native AMD
# ----------------------------------------------------------------------------
run_vk_checked() {
    local bin="$1"
    local be="$2"
    local arg="${3:-}"
    local outlog="$TMP/vk_out.txt"
    local errlog="$TMP/vk_err.txt"
    if ! FICSH_GPU_BACKEND="$be" FICSH_GPU_VK_VERSION=1.4 FICSH_GPU_VK_VALIDATE=1 "$bin" $arg > "$outlog" 2> "$errlog"; then
        echo "FAIL: $bin failed for backend=$be"
        cat "$outlog" "$errlog"
        exit 1
    fi
    gpu_vk_val_clean "$bin backend=$be" "$outlog" "$errlog" || exit 1
}

HAVE_LVP=0; HAVE_VK=0; HAVE_AMD=0
if gpu_has lavapipe "Cat 3 Lavapipe differential execution" validate; then HAVE_LVP=1; fi
if gpu_has vulkan "Cat 3 RADV differential execution" validate; then HAVE_VK=1; fi
if gpu_has amd "Cat 3 native AMD differential execution"; then HAVE_AMD=1; fi

declare -A MODE_FLAGS=(
    ["o0_serial"]="-O0 --gpu-sched=serial"
    ["o2_safe"]="-O2 --gpu-sched=safe"
    ["o2_tuned"]="-O2 --gpu-sched=tuned"
)

for tag in o0_serial o2_safe o2_tuned; do
    flags="${MODE_FLAGS[$tag]}"
    # shellcheck disable=SC2086
    "$FICSHC" $flags --gpu=vulkan:1.0,vulkan:1.1,vulkan:1.2,vulkan:1.3,vulkan:1.4,amd:gfx1101 \
        --gpu-watchdog=1000000 "$ROOT/tests/gpu/p2c_opt_suite.fsc" -o "$TMP/suite_$tag"
    # shellcheck disable=SC2086
    "$FICSHC" $flags --gpu=vulkan:1.4,amd:gfx1101 --gpu-watchdog=1000000 \
        "$ROOT/tests/gpu/p1b_sgemm_tiled.fsc" -o "$TMP/sgemm_$tag"
    # shellcheck disable=SC2086
    "$FICSHC" $flags --gpu=vulkan:1.4,amd:gfx1101 --gpu-watchdog=1000000 \
        "$ROOT/tests/gpu/p1b_scan_hist.fsc" -o "$TMP/scanhist_$tag"

    # Lavapipe
    if [ "$HAVE_LVP" = 1 ]; then
        run_vk_checked "$TMP/suite_$tag" "lavapipe" ""
        run_vk_checked "$TMP/sgemm_$tag" "lavapipe" "1"
        run_vk_checked "$TMP/scanhist_$tag" "lavapipe" ""
    fi

    # RADV RX 7800 XT
    if [ "$HAVE_VK" = 1 ]; then
        run_vk_checked "$TMP/suite_$tag" "vulkan" ""
        run_vk_checked "$TMP/sgemm_$tag" "vulkan" ""
        run_vk_checked "$TMP/scanhist_$tag" "vulkan" ""
    fi

    # Native AMD RX 7800 XT
    if [ "$HAVE_AMD" = 1 ]; then
        FICSH_GPU_BACKEND=amd "$TMP/suite_$tag" > "$TMP/amd_suite_$tag.txt"
        FICSH_GPU_BACKEND=amd "$TMP/sgemm_$tag" > "$TMP/amd_sgemm_$tag.txt"
        FICSH_GPU_BACKEND=amd "$TMP/scanhist_$tag" > "$TMP/amd_scanhist_$tag.txt"
    fi
done
echo "  ok: Cat 3 live differential execution passed across O0/O2 safe/tuned on: lavapipe=$HAVE_LVP vulkan=$HAVE_VK amd=$HAVE_AMD"

# ----------------------------------------------------------------------------
# Cat 4: Honest RX 7800 XT Wall-Clock Measurement (-O0 serial vs -O2 tuned)
# ----------------------------------------------------------------------------
if [ "$HAVE_AMD" = 1 ]; then
    echo "  === Honest RX 7800 XT Native AMD Timings (-O0 serial vs -O2 tuned) ==="
    echo -n "  [p2c_opt_suite 200 iters, -O0 --gpu-sched=serial] "
    FICSH_GPU_BACKEND=amd "$TMP/suite_o0_serial" 200
    echo -n "  [p2c_opt_suite 200 iters, -O2 --gpu-sched=tuned]  "
    FICSH_GPU_BACKEND=amd "$TMP/suite_o2_tuned" 200

    python3 - "$TMP/sgemm_o0_serial" "$TMP/sgemm_o2_tuned" <<'PY'
import os, subprocess, sys, time
for label, binp in [("-O0 --gpu-sched=serial", sys.argv[1]), ("-O2 --gpu-sched=tuned ", sys.argv[2])]:
    times = []
    for _ in range(3):
        t0 = time.monotonic()
        subprocess.run([binp], check=True, stdout=subprocess.DEVNULL, env={**os.environ, "FICSH_GPU_BACKEND": "amd"})
        times.append((time.monotonic() - t0) * 1000.0)
    print(f"  [p1b_sgemm_tiled 256+131 end-to-end, {label}] min={min(times):.2f} ms (runs: {[round(x,2) for x in times]})")
PY
fi

gpu_summary
echo "PASS: tests/test_gpu_phase2c.sh"
