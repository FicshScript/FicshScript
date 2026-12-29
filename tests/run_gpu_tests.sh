#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# Runs every GPU test: the offline checks (emit, spirv-val, code-object verifiers, ISA simulators, support
# matrix, CI bundles) always, and the live steps on every device found. A step whose tool or device is
# missing prints "skip: <what> (<why>)" and is counted; nothing fails just because there is no GPU.
#
#   tests/run_gpu_tests.sh [--offline] [--list] [FICSHC]
#
#   --offline                same as FICSH_GPU_LIVE=0: never touch a device
#   FICSH_GPU_REQUIRE=a,b    fail instead of skipping: tools amd nvidia vulkan lavapipe validation
#   GPU_SIM_JOBS=N           parallelism of the ISA simulators (default: all cores)
#   GPU_TEST_JOBS=N          parallelism across suite scripts (default: all cores when --offline, 1 when live)
#   GPU_TESTS_VERBOSE=1      list every skipped step, not just the reasons
#
# Exit codes: 0 pass (possibly with skips), 1 a check failed.

set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

LIST=0
while [ $# -gt 0 ]; do
    case "$1" in
        --offline) export FICSH_GPU_LIVE=0 ;;
        --list) LIST=1 ;;
        -*) echo "usage: $0 [--offline] [--list] [FICSHC]" >&2; exit 2 ;;
        *) break ;;
    esac
    shift
done
FICSHC="${1:-$ROOT/build/ficshc}"
export FICSHC
if [ "$LIST" != 1 ]; then
    if [ ! -x "$FICSHC" ]; then
        echo "FAIL: ficshc not found at $FICSHC (run ./build.sh --fetch first)" >&2
        exit 1
    fi
    echo "GPU environment: $(python3 "$ROOT/tests/gpu/gpu_env.py" --ficshc "$FICSHC" | head -n1)"
    FICSH_GPU_ENV_EVAL="$(python3 "$ROOT/tests/gpu/gpu_env.py" --ficshc "$FICSHC" --shell)"
    export FICSH_GPU_ENV_EVAL
    # gpu_nv_verify_install: every step gets tests/gpu/ficshc_nv_verify.sh as its compiler (FICSHC_REAL is the one
    # given here), so every NVIDIA compile in the suite runs with --debug-gpu=verify
    . "$ROOT/tests/gpu/gpu_env.sh"
fi

# name -> command (the phase scripts take the compiler as $1; keep the order: cheap and basic first)
SUITE=(
    "support-matrix:python3 $ROOT/tests/tools/check_gpu_support_matrix.py"
    "phase0:$ROOT/tests/test_gpu_phase0.sh $FICSHC"
    "gpu-targets:$ROOT/tests/gpu/test_gpu_targets.sh $FICSHC"
    "metal-offline:python3 $ROOT/tests/gpu/test_metal_offline.py $FICSHC"
    "vulkan-graphics:$ROOT/tests/gpu/test_vulkan_graphics.sh $FICSHC"
    "phase1a1:$ROOT/tests/test_gpu_phase1a1.sh $FICSHC"
    "phase1a2:$ROOT/tests/test_gpu_phase1a2.sh $FICSHC"
    "phase1a3:$ROOT/tests/test_gpu_phase1a3.sh $FICSHC"
    "phase1a4:$ROOT/tests/test_gpu_phase1a4.sh $FICSHC"
    "phase1b:$ROOT/tests/test_gpu_phase1b.sh $FICSHC"
    "phase2a:$ROOT/tests/test_gpu_phase2a.sh $FICSHC"
    "phase2b:$ROOT/tests/test_gpu_phase2b.sh $FICSHC"
    "phase2c:$ROOT/tests/test_gpu_phase2c.sh $FICSHC"
    "phase3a:$ROOT/tests/test_gpu_phase3a.sh $FICSHC"
    "phase3b:$ROOT/tests/test_gpu_phase3b.sh $FICSHC"
    "phase4:$ROOT/tests/test_gpu_phase4.sh $FICSHC"
    "c3-debug-flags:$ROOT/tests/gpu/test_c3_debug_flags.sh $FICSHC"
    "f6-diag-lint:$ROOT/tests/gpu/test_f6_diag_lint.sh $FICSHC"
    "c2-gpu-trap-modes:$ROOT/tests/gpu/test_c2_gpu_trap_modes.sh $FICSHC"
    "k4-ct-limits:$ROOT/tests/gpu/test_k4_ct_limits.sh $FICSHC"
    "k4-rt-limits:$ROOT/tests/gpu/test_k4_rt_limits.sh $FICSHC"
    "k1-k22-bounds-caps:$ROOT/tests/gpu/test_k1_k22_bounds_caps.sh $FICSHC"
    "c4-c5-emit-paths:$ROOT/tests/gpu/test_c4_c5_emit_paths.sh $FICSHC"
    "r5-platforms:$ROOT/tests/gpu/test_r5_platforms.sh $FICSHC"
    "r1-r4-r2-runtime:$ROOT/tests/gpu/test_r1_r4_r2_runtime.sh $FICSHC"
    "r3-gpu-resource:$ROOT/tests/gpu/test_r3_gpu_resource.sh $FICSHC"
    "j2-resource-contracts:$ROOT/tests/gpu/test_j2_resource_contracts.sh $FICSHC"
    "j2-leak-sites:$ROOT/tests/gpu/test_j2_leak_sites.sh $FICSHC"
    "r6-r8-vk-tables:$ROOT/tests/gpu/test_r6_r8_vk_tables.sh $FICSHC"
    "j1-async:$ROOT/tests/gpu/test_j1_async.sh $FICSHC"
    "k3-workgroup:$ROOT/tests/gpu/test_k3_workgroup.sh $FICSHC"
    "c6-gpu-off:$ROOT/tests/gpu/test_c6_gpu_off.sh $FICSHC"
    "b1-amd-p0-cdna:$ROOT/tests/gpu/test_b1_amd_p0_cdna_f64.sh $FICSHC"
    "b2-amd-p1-scratch:$ROOT/tests/gpu/test_b2_amd_p1_scratch_off.sh $FICSHC"
    "k7-nv-regbudget:$ROOT/tests/gpu/test_k7_nv_regbudget.sh $FICSHC"
    "nv-p0-bounds64:$ROOT/tests/gpu/test_nv_p0_bounds64.sh $FICSHC"
    "nv-p3-sm6x-temps:$ROOT/tests/gpu/test_nv_p3_sm6x_temps.sh $FICSHC"
    "nv7-pascal:$ROOT/tests/gpu/test_nv7_pascal.sh $FICSHC"
    "nv-p1-pred-spill:$ROOT/tests/gpu/test_nv_p1_pred_spill.sh $FICSHC"
    "k5-ballot:$ROOT/tests/gpu/test_k5_ballot.sh $FICSHC"
    "b7-fma-backend:$ROOT/tests/gpu/test_b7_fma_backend.sh $FICSHC"
    "k9-loop-phi:$ROOT/tests/gpu/test_k9_loop_phi.sh $FICSHC"
    "perf-unroll:$ROOT/tests/gpu/test_perf_unroll.sh $FICSHC"
    "perf-lds:$ROOT/tests/gpu/test_perf_lds.sh $FICSHC"
    "b9-struct-nvbrk:$ROOT/tests/gpu/test_b9_struct_nvbrk.sh $FICSHC"
    "k13-params33:$ROOT/tests/gpu/test_k13_params33.sh $FICSHC"
    "enum-values:$ROOT/tests/gpu/test_enum_values.sh $FICSHC"
    "f2-when-targets:$ROOT/tests/gpu/test_f2_when_targets.sh $FICSHC"
    "f4-gpu-diag:$ROOT/tests/gpu/test_f4_gpu_diag.sh $FICSHC"
    "c4-plain-helper-dev:$ROOT/tests/gpu/test_c4_plain_helper_dev.sh $FICSHC"
    "f5-k5p3-bitops:$ROOT/tests/gpu/test_f5_k5p3_host_indep_bitops.sh $FICSHC"
    "f1-infer:$ROOT/tests/gpu/test_f1_infer.sh $FICSHC"
    "h4h-loop-return:$ROOT/tests/gpu/test_h4h_loop_return.sh $FICSHC"
    "k16-std-math:$ROOT/tests/gpu/test_k16_std_math_gpu.sh $FICSHC"
    "k12-ssbo-ptr:$ROOT/tests/gpu/test_k12_ssbo_ptr.sh $FICSHC"
    "k8-atomics64:$ROOT/tests/gpu/test_k8_atomics64.sh $FICSHC"
    "k21-long-branch:$ROOT/tests/gpu/test_k21_amd_long_branch.sh $FICSHC"
    "g1b-sgpr-temps:$ROOT/tests/gpu/test_g1b_amd_sgpr_temps.sh $FICSHC"
    "g1c-priv-v128:$ROOT/tests/gpu/test_g1c_amd_priv_v128.sh $FICSHC"
    "g1d-vgpr-temps:$ROOT/tests/gpu/test_g1d_amd_vgpr_temps.sh $FICSHC"
    "g1d-store-hazard:$ROOT/tests/gpu/test_g1d_amd_store_hazard.sh $FICSHC"
    "k14-atomics64:$ROOT/tests/gpu/test_k14_amd_atomics64.sh $FICSHC"
    "g2-ds-cas:$ROOT/tests/gpu/test_g2_amd_ds_cas.sh $FICSHC"
    "k17-amd-simd:$ROOT/tests/gpu/test_k17_amd_simd.sh $FICSHC"
    "k18-amd-sqrt:$ROOT/tests/gpu/test_k18_amd_sqrt.sh $FICSHC"
    "g4-loop-cond:$ROOT/tests/gpu/test_g4_loop_cond.sh $FICSHC"
    "h4e-amd-loop-entry:$ROOT/tests/gpu/test_h4e_amd_loop_entry.sh $FICSHC"
    "h4f-amd-loop-return:$ROOT/tests/gpu/test_h4f_amd_loop_return.sh $FICSHC"
    "h4i-loop-break:$ROOT/tests/gpu/test_h4i_loop_break.sh $FICSHC"
    "g4-verify-listing:$ROOT/tests/gpu/test_g4_verify_listing.sh $FICSHC"
    "g5-kernarg:$ROOT/tests/gpu/test_g5_amd_kernarg.sh $FICSHC"
    "g5-f32-subnormals:$ROOT/tests/gpu/test_g5_amd_f32_subnormals.sh $FICSHC"
 "g5-vk10-int8:$ROOT/tests/gpu/test_g5_vk10_int8.sh $FICSHC"
 "g5-reload-wait:$ROOT/tests/gpu/test_g5_amd_reload_wait.sh $FICSHC"
 "g5-waitcnt-layout:$ROOT/tests/gpu/test_g5_amd_waitcnt_layout.sh $FICSHC"
    "g5b-vk-validation:$ROOT/tests/gpu/test_g5b_vk_validation.sh $FICSHC"
    "g5b-vk-denorm:$ROOT/tests/gpu/test_g5b_vk_denorm.sh $FICSHC"
    "g5c-vk-push-const:$ROOT/tests/gpu/test_g5c_vk_push_const.sh $FICSHC"
    "g5c-vk-half:$ROOT/tests/gpu/test_g5c_vk_half.sh $FICSHC"
    "g5c-vk-float-controls:$ROOT/tests/gpu/test_g5c_vk_float_controls.sh $FICSHC"
    "g6a-amd-hazards:$ROOT/tests/gpu/test_g6a_amd_hazards.sh $FICSHC"
    "h4g-amd-smem:$ROOT/tests/gpu/test_h4g_amd_smem.sh $FICSHC"
    "k19-batch-unordered:$ROOT/tests/gpu/test_k19_batch_unordered.sh $FICSHC"
    "k2-wave64:$ROOT/tests/gpu/test_k2_wave64.sh $FICSHC"
    "g6b-amd-wwm:$ROOT/tests/gpu/test_g6b_amd_wwm.sh $FICSHC"
    "g6b-skip-msg:$ROOT/tests/gpu/test_g6b_skip_msg.sh $FICSHC"
    "g6b-vk-sgext:$ROOT/tests/gpu/test_g6b_vk_sgext.sh $FICSHC"
    "g7-coop-collective:$ROOT/tests/gpu/test_g7_coop_collective.sh $FICSHC"
    "g8-amd-memmodel:$ROOT/tests/gpu/test_g8_amd_memmodel.sh $FICSHC"
    "g8-spv-atomics:$ROOT/tests/gpu/test_g8_spv_atomics.sh $FICSHC"
    "f3-spv-phi-split:$ROOT/tests/gpu/test_f3_spv_phi_split.sh $FICSHC"
    "h1-nv-poison-guard:$ROOT/tests/gpu/test_h1_nv_poison_guard.sh $FICSHC"
    "h2-trap-record:$ROOT/tests/gpu/test_h2_trap_record.sh $FICSHC"
    "i1-strict:$ROOT/tests/gpu/test_i1_strict.sh $FICSHC"
    "h2b-nv-spill:$ROOT/tests/gpu/test_h2b_nv_spill.sh $FICSHC"
    "k17-nv-simd:$ROOT/tests/gpu/test_k17_nv_simd.sh $FICSHC"
    "k18-nv-sqrt:$ROOT/tests/gpu/test_k18_nv_sqrt.sh $FICSHC"
    "h3b-half:$ROOT/tests/gpu/test_h3b_half.sh $FICSHC"
    "h3c-ptx-versions:$ROOT/tests/gpu/test_h3c_ptx_versions.sh $FICSHC"
    "h4-params:$ROOT/tests/gpu/test_h4_params.sh $FICSHC"
    "h4b-loop:$ROOT/tests/gpu/test_h4b_loop.sh $FICSHC"
    "h4c-cubin:$ROOT/tests/gpu/test_h4c_cubin.sh $FICSHC"
    "nv1-cubin:$ROOT/tests/gpu/test_nv1_cubin.sh $FICSHC"
    "nv15-sass-only:$ROOT/tests/gpu/test_nv15_sass_only.sh $FICSHC"
    "h4d-deps:$ROOT/tests/gpu/test_h4d_deps.sh $FICSHC"
    "h5-nv:$ROOT/tests/gpu/test_h5_nv.sh $FICSHC"
    "nv2-subgroups:$ROOT/tests/gpu/test_nv2_subgroups.sh $FICSHC"
    "gpu-regress:$ROOT/tests/gpu/test_gpu_regress.sh $FICSHC"
    "isa-sim:$ROOT/tests/test_gpu_sim.sh $FICSHC"
    "bundles:$ROOT/tests/test_gpu_bundles.sh $FICSHC"
)
if [ "$LIST" = 1 ]; then
    for e in "${SUITE[@]}"; do echo "${e%%:*}"; done
    exit 0
fi
LOGDIR="$(mktemp -d)"
trap 'rm -rf "$LOGDIR"' EXIT
n=${#SUITE[@]}
if [ -n "${GPU_TEST_JOBS:-}" ]; then
    JOBS="$GPU_TEST_JOBS"
elif [ "${FICSH_GPU_LIVE:-1}" = "0" ]; then
    JOBS="$(nproc 2>/dev/null || echo 4)"
else
    JOBS=1
fi
if [ "$JOBS" -lt 1 ] 2>/dev/null; then JOBS=1; fi
if [ "$JOBS" -eq 1 ]; then
    i=0
    total_skips=0
    t_all=$(date +%s)
    for e in "${SUITE[@]}"; do
        i=$((i + 1))
        name="${e%%:*}"
        cmd="${e#*:}"
        t0=$(date +%s)
        if ! bash -c "$cmd" >"$LOGDIR/$name.log" 2>&1; then
            echo "  [$i/$n] $name: FAILED"
            sed -e 's/^/    | /' "$LOGDIR/$name.log" | tail -n 40
            exit 1
        fi
        dt=$(( $(date +%s) - t0 ))
        skips=$(grep -c '^  skip: ' "$LOGDIR/$name.log" || true)
        oks=$(grep -c '^  ok: ' "$LOGDIR/$name.log" || true)
        total_skips=$((total_skips + skips))
        echo "  [$i/$n] $name: ok (${oks} checks, ${skips} skipped, ${dt}s)"
        grep '^  skip: ' "$LOGDIR/$name.log" >> "$LOGDIR/all_skips.txt" || true
        if [ "${GPU_TESTS_VERBOSE:-0}" = 1 ]; then grep '^  skip: ' "$LOGDIR/$name.log" | cut -c1-220; fi
    done
    if [ "$total_skips" -gt 0 ]; then
        echo "  skipped steps, by reason:"
        sed -e 's/^.* -- //' "$LOGDIR/all_skips.txt" | sort | uniq -c | sort -rn | sed -e 's/^ *\([0-9]*\) \(.*\)$/    \1 x \2/' | cut -c1-200
    fi
    echo "  ok: GPU tests passed in $(( $(date +%s) - t_all ))s (${total_skips} steps skipped)"
else
    # Keep per-test simulator parallelism modest when many suite scripts run concurrently.
    if [ -z "${GPU_SIM_JOBS:-}" ]; then export GPU_SIM_JOBS=1; fi
    printf '%s\n' "${SUITE[@]}" > "$LOGDIR/suite.txt"
    python3 - "$LOGDIR" "$JOBS" "${GPU_TESTS_VERBOSE:-0}" << 'PY'
import concurrent.futures, os, re, subprocess, sys, time

logdir, jobs, verbose = sys.argv[1], int(sys.argv[2]), sys.argv[3] == "1"
entries = []
with open(os.path.join(logdir, "suite.txt")) as f:
    for line in f:
        line = line.rstrip("\n")
        if not line:
            continue
        name, cmd = line.split(":", 1)
        entries.append((name, cmd))

# Start known heavy scripts first so they do not become tail stragglers.
HEAVY = {
    "k17-amd-simd": 0, "k21-long-branch": 1, "k14-atomics64": 2,
    "g1d-vgpr-temps": 3, "isa-sim": 4, "bundles": 5, "k9-loop-phi": 6,
    "g2-ds-cas": 7, "b9-struct-nvbrk": 8, "metal-offline": 9,
}
ordered = sorted(entries, key=lambda e: HEAVY.get(e[0], 100))
total = len(ordered)
t_all = time.monotonic()
done = 0
total_skips = 0
skip_lines = []
failed = []

def run_one(item):
    name, cmd = item
    t0 = time.monotonic()
    log_path = os.path.join(logdir, f"{name}.log")
    with open(log_path, "w") as lf:
        rc = subprocess.call(["bash", "-c", cmd], stdout=lf, stderr=subprocess.STDOUT)
    dt = int(round(time.monotonic() - t0))
    return name, rc, dt, log_path

with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as ex:
    futs = [ex.submit(run_one, item) for item in ordered]
    for fut in concurrent.futures.as_completed(futs):
        name, rc, dt, log_path = fut.result()
        done += 1
        with open(log_path, errors="replace") as lf:
            text = lf.read()
        if rc != 0:
            print(f"  [{done}/{total}] {name}: FAILED ({dt}s)", flush=True)
            tail = text.splitlines()[-40:]
            for tl in tail:
                print(f"    | {tl}", flush=True)
            failed.append(name)
            continue
        skips = [l for l in text.splitlines() if l.startswith("  skip: ")]
        oks = sum(1 for l in text.splitlines() if l.startswith("  ok: "))
        total_skips += len(skips)
        skip_lines.extend(skips)
        print(f"  [{done}/{total}] {name}: ok ({oks} checks, {len(skips)} skipped, {dt}s)", flush=True)
        if verbose:
            for sl in skips:
                print(sl[:220], flush=True)

if failed:
    print(f"  FAIL: {len(failed)} test(s) failed: {' '.join(failed)}", file=sys.stderr)
    sys.exit(1)
if total_skips > 0:
    counts = {}
    for sl in skip_lines:
        reason = re.sub(r"^.* -- ", "", sl)
        counts[reason] = counts.get(reason, 0) + 1
    print("  skipped steps, by reason:")
    for reason, cnt in sorted(counts.items(), key=lambda x: (-x[1], x[0])):
        print(f"    {cnt} x {reason}"[:200])
print(f"  ok: GPU tests passed in {int(round(time.monotonic() - t_all))}s ({total_skips} steps skipped, {jobs} jobs)")
PY
fi
