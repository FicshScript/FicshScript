#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# I1: strict pointer ranges, partial subgroup participation, shared shadow and guard elision.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
. "$ROOT/tests/gpu/gpu_env.sh"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
SRC="$ROOT/tests/gpu/i1_strict.fsc"
python3 -I "$ROOT/tests/gpu/i1_strict.py" "$FICSHC" "$WORK" amd:gfx1101 amd:gfx942 \
    nvidia:sm_61 nvidia:sm_89 nvidia-ptx:sm_89

emit_ptx() {
    local out="$WORK/$1"
    shift
    mkdir "$out"
    "$FICSHC" -O2 --gpu=nvidia-ptx:sm_89 --gpu-emit-only --gpu-emit-dir="$out" "$@" "$SRC"
}
strict="$WORK/nvidia-ptx_sm_89-O2/raw.ptx"
emit_ptx fast --gpu-trap=fast --memory=strict
emit_ptx off --memory=provenance --gpu-trap=off
for mode in strict provenance full; do
    emit_ptx "auto_$mode" --memory="$mode"
    cmp "$strict" "$WORK/auto_$mode/raw.ptx"
done
for mode in fast verified tsan; do
    emit_ptx "auto_$mode" --memory="$mode"
    cmp "$WORK/fast/raw.ptx" "$WORK/auto_$mode/raw.ptx"
done
emit_ptx auto_off --memory=off
cmp "$WORK/off/raw.ptx" "$WORK/auto_off/raw.ptx"
emit_ptx noproof --gpu-trap=strict --no-proof-elision
emit_ptx noaudit --gpu-trap=strict --no-mem-audit
sed -n '/.entry clean(/,/^}/p' "$strict" > "$WORK/clean"
grep -Eq '^\s*ld.global.b32' "$WORK/clean"
sed -n '/.entry before(/,/^}/p' "$strict" > "$WORK/before"
grep -q '@%tp0 ld.global.b32' "$WORK/before"
for v in noproof noaudit; do
    sed -n '/.entry clean(/,/^}/p' "$WORK/$v/raw.ptx" > "$WORK/guarded"
    grep -q '@%tp0 ld.global.b32' "$WORK/guarded"
    grep -q 'vote.sync.ballot' "$WORK/$v/raw.ptx"
done
echo "  ok: automatic modes, explicit overrides, inlined @no_bounds_check, poison proof switches"

cat > "$WORK/unknown.fsc" <<'EOF'
@kernel(workgroup = [32,1,1])
fn bad(x: u64) { let p = x as *global u32; *p = 9u32 }
fn main() -> i64 { return 0 }
EOF
"$FICSHC" --gpu=amd:gfx1101 --gpu-trap=strict --diagnostics=json --gpu-emit-only \
    --gpu-emit-dir="$WORK" "$WORK/unknown.fsc" > "$WORK/warn"
python3 -I - "$WORK/warn" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
assert (d['severity'], d['code'], d['line']) == ('warning', 'gpu_pointer_origin', 2), d
PY
for check in --check --gpu-emit-only; do
    if "$FICSHC" --gpu=amd:gfx1101 --gpu-trap=strict "$check" --gpu-emit-dir="$WORK" \
            "$ROOT/tests/gpu/cases/I1_shadow_limit.fsc" 2> "$WORK/err"; then exit 1; fi
    grep -q '65536 bytes plus 8192 bytes added by the compiler' "$WORK/err"
    "$FICSHC" --gpu=amd:gfx1101 --gpu-trap=strict "$check" --gpu-emit-dir="$WORK" \
        "$ROOT/tests/gpu/cases/I1_shadow_fits.fsc"
done
echo "  ok: pointer origin warning and LDS headroom"

# Only the compiler's shadow effects are invisible to the uniform-load proof.
# Check both a dispatch-time global read and a published shared read in one kernel.
cat > "$WORK/mixed.fsc" <<'EOF'
@kernel(workgroup = [64, 1, 1])
fn mixed(a: []const global u32) {
    @shared var s: [2]u32
    if a[0] != 0u32 { @barrier_workgroup() }
    if @local_id_x() == 0u32 { s[0] = 1u32 }
    @barrier_workgroup()
    if s[0] != 0u32 { @barrier_workgroup() }
}
fn main() -> i64 { return 0 }
EOF
cat > "$WORK/user_atomic.fsc" <<'EOF'
@kernel(workgroup = [64, 1, 1])
fn user_atomic() {
    @shared var s: [2]u32
    if @local_id_x() == 0u32 { s[0] = 1u32; s[1] = 1u32 }
    @barrier_workgroup()
    let _ = @atomic_load(&s[1], relaxed)
    if s[0] != 0u32 { @barrier_workgroup() }
}
fn main() -> i64 { return 0 }
EOF
for opt in -O0 -O2; do
    flags=("$opt" --gpu=amd:gfx1101,vulkan:1.4,nvidia:sm_89 --gpu-trap=strict --gpu-emit-only --gpu-emit-dir="$WORK")
    for src in "$WORK/mixed.fsc" "$ROOT"/tests/gpu/cases/{H4_load_uniform,G7_coop_lane_args}_ok.fsc; do
        "$FICSHC" "${flags[@]}" "$src"
    done
    for src in "$WORK/user_atomic.fsc" "$ROOT"/tests/gpu/cases/{H4_load_uniform,G7_coop_lane_args}_err.fsc; do
        if "$FICSHC" "${flags[@]}" "$src" 2> "$WORK/err"; then exit 1; fi
        case "$src" in
            *user_atomic.fsc) count=1 ;;
            *H4_load_uniform_err.fsc) count=5 ;;
            *G7_coop_lane_args_err.fsc) count=4 ;;
        esac
        [[ $(grep -c '\[gpu_barrier_div\]' "$WORK/err") = "$count" ]]
    done
done
echo "  ok: strict shadow preserves uniform barriers and cooperative strides, user effects still invalidate loads"

if gpu_tool spirv "strict modules on all Vulkan levels"; then
    for level in 1.0 1.1 1.2 1.3 1.4; do
        out="$WORK/$level"
        mkdir "$out"
        "$FICSHC" -O2 --gpu="vulkan:$level" --gpu-trap=strict --gpu-emit-only --gpu-emit-dir="$out" "$SRC"
        for mod in "$out"/*.spv; do spirv-val "$mod"; done
        spirv-dis "$out"/raw*.spv > "$WORK/dis"
        if [[ $level = 1.0 || $level = 1.1 ]]; then grep -q OpArrayLength "$WORK/dis"; fi
        if [[ $level != 1.0 ]]; then
            spirv-dis "$out"/participation*.spv > "$WORK/dis"
            grep -q OpGroupNonUniformBallotBitCount "$WORK/dis"
        fi
    done
    echo "  ok: SPIR-V validates, SSBO OpArrayLength and subgroup participation emitted"
fi

# The same sorted registry serves non-Vulkan allocations (zero handle).
cat > "$WORK/table.fsc" <<'EOF'
import std.gpu
@allow(mem_all)
fn main() -> i64 {
    var st: GpuRtState
    var q: GpuQueue
    q.state = (&st) as *u8
    defer gpu_buf_teardown(&st)
    var pair: [2]u64
    let p = 0x100000000u64
    if gpu_vk_buf_register(&st, p, 0u64, 7) != 0 { return 1 }
    __ficsh_gpu_ptr_extent(&q, p + 6u64, &pair[0])
    if pair[0] != p || pair[1] != 7u64 { return 2 }
    __ficsh_gpu_ptr_extent(&q, p + 7u64, &pair[0])
    if pair[0] != 0u64 || pair[1] != 0u64 { return 3 }
    gpu_vk_buf_unregister(&st, p, 0u64)
    __ficsh_gpu_ptr_extent(&q, p, &pair[0])
    if pair[0] != 0u64 || pair[1] != 0u64 { return 4 }
    return 0
}
EOF
"$FICSHC" -O2 "$WORK/table.fsc" -o "$WORK/table"
"$WORK/table"
echo "  ok: native allocation, interior, one-past and freed pointers"

echo 'import std.gpu' > "$WORK/live.fsc"
sed '/^fn main/d' "$SRC" >> "$WORK/live.fsc"
cat >> "$WORK/live.fsc" <<'EOF'
fn main(argc: i64, argv: **u8) -> i64 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { return 77 }
    defer gpu_shutdown(&dev)
    var q = gpu_queue(&dev)
    var b = gpu_alloc[u32](&dev, 32)
    defer gpu_free(&dev, &b)
    let cfg = GpuLaunchCfg { grid: Dim3 { x: 1u32, y: 1u32, z: 1u32 },
        workgroup: Dim3 { x: 32u32, y: 1u32, z: 1u32 }, shared_bytes: 0u32 }
    let mode = (argv[1][0] - ('0' as u8)) as u32
    if mode <= 1u32 {
        let rc = @gpu_launch(&q, cfg, raw, gpu_ptr(&b) + 2, 29u32 + mode)
        if rc != 0 { return rc }
        var data: [32]u32
        if gpu_download(&q, data[..], &b) != 0 || data[31] != 123u32 { return 11 }
    } else if mode == 2u32 {
        var z = gpu_alloc[u32](&dev, 0)
        defer gpu_free(&dev, &z)
        return @gpu_launch(&q, cfg, raw, gpu_ptr(&z), 0u32)
    } else if mode == 3u32 {
        return @gpu_launch(&q, cfg, tile, gpu_slice(&b), 31u32)
    } else if mode == 4u32 {
        return @gpu_launch(&q, cfg, shared_ptr, gpu_slice(&b), 1u32)
    } else if mode == 5u32 {
        return @gpu_launch(&q, cfg, partial_word, gpu_slice(&b), 31u32)
    } else {
        let rc = @gpu_launch(&q, cfg, tile, gpu_slice(&b), 32u32)
        if rc != 0 { return rc }
        var data: [32]u32
        if gpu_download(&q, data[..], &b) != 0 { return 12 }
        for i in 0..32 { if data[i] != 331u32 - (i as u32) { return 13 } }
    }
    return 0
}
EOF
for level in 1.0 1.1 1.2; do
    "$FICSHC" -O2 --memory=off --gpu-trap=strict --gpu="amd:gfx1101,vulkan:$level" "$WORK/live.fsc" -o "$WORK/live"
    for be in amd vulkan lavapipe; do
        if [[ $be = amd && $level != 1.2 ]]; then continue; fi
        gpu_has "$be" "$be strict checks, bundle Vulkan $level" || continue
        for mode in 0 1 2 3 4 5 6; do
            rc=0
            env FICSH_GPU_BACKEND="$be" FICSH_GPU_VK_VALIDATE="${GPU_HAVE_VK_VALIDATE:-0}" \
                timeout 20s "$WORK/live" "$mode" > "$WORK/out" 2> "$WORK/err" || rc=$?
            gpu_vk_val_clean "$be $mode" "$WORK/out" "$WORK/err"
            case "$mode" in
                0|6) kind=0 ;;
                3|5) kind=4 ;;
                *) kind=7 ;;
            esac
            if [[ $kind = 0 && $rc = 0 ]]; then continue; fi
            if [[ $kind != 0 && $rc = 134 ]] && grep -q "kind=$kind line=[1-9]" "$WORK/err"; then continue; fi
            echo "FAIL: $be $level mode=$mode rc=$rc (expected kind $kind)" >&2
            cat "$WORK/out" "$WORK/err" >&2
            exit 1
        done
        echo "  ok: $be Vulkan $level bundle, host pack, launch and trap readback"
    done
done
gpu_summary
