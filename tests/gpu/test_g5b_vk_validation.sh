#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# G5b Part A: Vulkan validation messages on either stream, and the 8/16-bit push constants they exposed.
#
# The Khronos validation layer prints its messages to stdout (the runtime installs no debug messenger), while the live
# tests used to grep only stderr. Every live test that sets FICSH_GPU_VK_VALIDATE=1 now passes both streams to
# gpu_vk_val_clean (tests/gpu/gpu_env.sh). Checking stdout showed that a kernel with u16 parameters (K12/K13's
# k_params35) gave an invalid Vulkan 1.0 module: StoragePushConstant16 without SPV_KHR_16bit_storage
# (VUID-VkShaderModuleCreateInfo-pCode-08737/-08740, VUID-RuntimeSpirv-storagePushConstant16-06333). The same held for
# 8-bit and bool parameters on Vulkan 1.0 and 1.1 (StoragePushConstant8 without SPV_KHR_8bit_storage).
#
#   1. gpu_vk_val_clean fails on validation layer messages (as the layer prints them) on stdout or on stderr, and
#      passes clean runs (results, FICSH_GPU_DEBUG lines, trap lines).
#   2. g5b_pc (u16, i16, u8, i8, bool, a struct with u16/u8/i16/u32 fields and a u32, all push constants) compiles for
#      Vulkan 1.0-1.4 at -O0/-O2 and passes spirv-val; the 1.0 module declares SPV_KHR_16bit_storage and
#      SPV_KHR_8bit_storage, the 1.1 module SPV_KHR_8bit_storage, 1.2+ neither (core).
#   3. Live RADV and lavapipe on Vulkan 1.0, 1.1, 1.2 and 1.4 with the validation layer: exact results for both bool
#      values and no validation message on either stream; on 1.0 the runtime enables the 16/8-bit storage extensions.
#      A device without 16/8-bit push constants refuses the kernel on every version (exit 4, "requires capability
#      push_constant_16bit"/"push_constant_8bit"; G5c, tests/gpu/test_g5c_vk_push_const.sh).

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
. "$ROOT/tests/gpu/gpu_env.sh"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
fail() { echo "FAIL: $*" >&2; exit 1; }

# 1. the helper, on canned output (messages as VK_LAYER_KHRONOS_validation 1.4.3xx prints them)
c="$WORK/canned"
mkdir -p "$c"
printf 'PASS g5b_pc\n' > "$c/clean.out"
cat > "$c/clean.err" << 'EOF'
[ficsh-gpu vulkan] Vulkan 1.0: shaderInt8 enabled via VK_KHR_shader_float16_int8
[ficsh-gpu trap] backend=lavapipe kind=1 line=17 wg=(0,0,0) loc=(0,0,0) idx=256 len=256 (index out of bounds)
EOF
cat > "$c/error.out" << 'EOF'
PASS g5b_pc
Validation Error: [ VUID-VkShaderModuleCreateInfo-pCode-08737 ] | MessageID = 0xa5625282
vkCreateShaderModule(): pCreateInfo->pCode (spirv-val produced an error):
Capability StoragePushConstant16 is not allowed by Vulkan 1.0 specification (or requires extension)
EOF
printf 'Validation Warning: [ WARNING-CreateInstance-debug-warning ] | MessageID = 0x822806fa\n' > "$c/warning.out"
printf 'Validation Performance Warning: [ BestPractices-vkCreateBuffer-sharing-mode-exclusive ] | MessageID = 0x1\n' > "$c/perf.out"
printf 'Validation Information: [ WARNING-CreateInstance-status-message ] | MessageID = 0x2\n' > "$c/info.out"
printf 'Validation Error: [ SYNC-HAZARD-WRITE-AFTER-READ ] Objects: 1\n' > "$c/sync.err"
printf 'Validation Layer Error: unknown setting\n' > "$c/layer.err"
printf 'Objects: 0\n[ UNASSIGNED-CoreValidation-DrawState-InvalidRenderpass ]\n' > "$c/unassigned.out"
val_rc() { (gpu_vk_val_clean "$@") 2> "$c/msg.txt" && echo 0 || echo 1; }
[ "$(val_rc "clean" "$c/clean.out" "$c/clean.err")" = 0 ] || fail "gpu_vk_val_clean rejects a clean run: $(cat "$c/msg.txt")"
for m in error.out warning.out perf.out info.out unassigned.out; do
    [ "$(val_rc "stdout $m" "$c/$m" "$c/clean.err")" = 1 ] || fail "gpu_vk_val_clean misses $m on stdout"
    grep -q "FAIL: stdout $m: Vulkan validation layer messages:" "$c/msg.txt" || fail "no FAIL line for $m: $(cat "$c/msg.txt")"
    [ "$(val_rc "stderr $m" "$c/clean.out" "$c/$m")" = 1 ] || fail "gpu_vk_val_clean misses $m on stderr"
done
for m in sync.err layer.err; do
    [ "$(val_rc "stderr $m" "$c/clean.out" "$c/$m")" = 1 ] || fail "gpu_vk_val_clean misses $m"
done
[ "$(val_rc "missing" "$c/clean.out" "$c/none.err")" = 1 ] || fail "gpu_vk_val_clean passes a missing output file"
[ "$(val_rc "no files")" = 1 ] || fail "gpu_vk_val_clean passes without output files"
grep -rl 'FICSH_GPU_VK_VALIDATE' "$ROOT/tests" --include='*.sh' | while read -r t; do
    case "$t" in */gpu_env.sh | */test_g5b_vk_validation.sh) continue ;; esac
    grep -q 'gpu_vk_val_clean' "$t" || fail "$t runs the validation layer but never calls gpu_vk_val_clean"
done
echo "  ok: gpu_vk_val_clean fails on layer messages on stdout or stderr and passes clean runs; every validated live test calls it"

# 2. small-integer and bool push constants: SPIR-V for Vulkan 1.0-1.4
cat > "$WORK/pc.fsc" << 'EOF'
import std.io
import std.gpu

struct SP { a: u16, b: u8, c: i16, d: u32 }

@kernel(workgroup = [64, 1, 1])
fn g5b_pc(o: []global u32, a: u16, b: i16, c: u8, d: i8, f: bool, s: SP, k: u32) {
    let i = @global_id_x()
    let base = i * 8u32
    o[base] = (a as u32) + i
    o[base + 1u32] = ((b as i32) + (i as i32)) as u32
    o[base + 2u32] = (c as u32) * 3u32 + i
    o[base + 3u32] = ((d as i32) - (i as i32)) as u32
    var fv: u32 = 5u32
    if f { fv = 9u32 }
    o[base + 4u32] = fv + i
    o[base + 5u32] = (s.a as u32) + ((s.b as u32) << 16u32) + i
    o[base + 6u32] = (((s.c as i32) * 2i32) as u32) + s.d + i
    o[base + 7u32] = k ^ i
}

fn check(h: []u32, a: u16, b: i16, c: u8, d: i8, f: bool, s: SP, k: u32) -> bool {
    var i: i64 = 0
    while i < 64 {
        let iu = i as u32
        var fv: u32 = 5u32
        if f { fv = 9u32 }
        let base = i * 8
        if h[base] != (a as u32) + iu { return false }
        if h[base + 1] != ((b as i32) + (i as i32)) as u32 { return false }
        if h[base + 2] != (c as u32) * 3u32 + iu { return false }
        if h[base + 3] != ((d as i32) - (i as i32)) as u32 { return false }
        if h[base + 4] != fv + iu { return false }
        if h[base + 5] != (s.a as u32) + ((s.b as u32) << 16u32) + iu { return false }
        if h[base + 6] != (((s.c as i32) * 2i32) as u32) + s.d + iu { return false }
        if h[base + 7] != (k ^ iu) { return false }
        i += 1
    }
    return true
}

fn main() -> i32 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { io_eprintln("SKIP: no GPU device"); return 77i32 }
    defer gpu_shutdown(&dev)
    var q = gpu_queue(&dev)
    var bo = gpu_alloc[u32](&dev, 512)
    defer gpu_free(&dev, &bo)
    let cfg = GpuLaunchCfg {
        grid: Dim3 { x: 1u32, y: 1u32, z: 1u32 },
        workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 },
        shared_bytes: 0u32,
    }
    var h: [512]u32
    let s1 = SP { a: 0xBEEFu16, b: 0xABu8, c: -7i16, d: 1000u32 }
    var rc = @gpu_launch(&q, cfg, g5b_pc, gpu_slice(&bo), 0xFFFEu16, -1234i16, 200u8, -100i8, true, s1, 0xDEADBEEFu32)
    if rc == GPU_ERR_UNSUPPORTED { io_eprintln("launch g5b_pc: GPU_ERR_UNSUPPORTED"); return 4i32 }
    if rc != GPU_OK { io_eprintln("launch g5b_pc failed"); return 3i32 }
    if gpu_download(&q, h[0..512], &bo) != GPU_OK { return 5i32 }
    if !check(h[0..512], 0xFFFEu16, -1234i16, 200u8, -100i8, true, s1, 0xDEADBEEFu32) {
        io_eprintln("FAIL g5b_pc (f = true)"); return 1i32
    }
    let s2 = SP { a: 1u16, b: 0x7Fu8, c: 32767i16, d: 0xFFFFFF00u32 }
    rc = @gpu_launch(&q, cfg, g5b_pc, gpu_slice(&bo), 7u16, 32767i16, 0u8, 127i8, false, s2, 3u32)
    if rc != GPU_OK { io_eprintln("launch g5b_pc (f = false) failed"); return 3i32 }
    if gpu_download(&q, h[0..512], &bo) != GPU_OK { return 5i32 }
    if !check(h[0..512], 7u16, 32767i16, 0u8, 127i8, false, s2, 3u32) {
        io_eprintln("FAIL g5b_pc (f = false)"); return 1i32
    }
    io_println("PASS g5b_pc")
    return 0i32
}
EOF
VKS="1.0 1.1 1.2 1.3 1.4"
gpus="$(for v in $VKS; do printf 'vulkan:%s,' "$v"; done)"
for o in O0 O2; do
    d="$WORK/spv_$o"
    mkdir -p "$d"
    "$FICSHC" -$o -I "$ROOT" --gpu="${gpus%,}" --gpu-emit-only --gpu-emit-dir="$d" "$WORK/pc.fsc" 2> "$d/err.txt" ||
        fail "-$o: g5b_pc did not compile for Vulkan 1.0-1.4: $(head -n 3 "$d/err.txt")"
done
if gpu_tool spirv "G5b spirv-val of 8/16-bit push constants"; then
    for o in O0 O2; do
        d="$WORK/spv_$o"
        for v in $VKS; do
            s="$d/g5b_pc.vk${v/./}.spv"
            [ -f "$s" ] || fail "-$o: no Vulkan $v module ($(ls "$d" | tr '\n' ' '))"
            spirv-val --target-env "vulkan$v" "$s" > "$d/val.txt" 2>&1 ||
                fail "-$o vulkan:$v: spirv-val: $(head -n 3 "$d/val.txt")"
            spirv-dis "$s" > "$d/vk${v/./}.spvasm" 2>&1 || fail "-$o vulkan:$v: spirv-dis"
            a="$d/vk${v/./}.spvasm"
            grep -q "OpCapability StoragePushConstant16" "$a" || fail "-$o vulkan:$v: no StoragePushConstant16"
            grep -q "OpCapability StoragePushConstant8" "$a" || fail "-$o vulkan:$v: no StoragePushConstant8"
            e16=0; e8=0
            grep -q 'OpExtension "SPV_KHR_16bit_storage"' "$a" && e16=1
            grep -q 'OpExtension "SPV_KHR_8bit_storage"' "$a" && e8=1
            want="$e16$e8"
            case "$v" in 1.0) [ "$want" = 11 ] ;; 1.1) [ "$want" = 01 ] ;; *) [ "$want" = 00 ] ;; esac ||
                fail "-$o vulkan:$v: storage extensions declared (16-bit, 8-bit) = ($e16, $e8)"
        done
    done
    echo "  ok: g5b_pc passes spirv-val for Vulkan 1.0-1.4 (-O0/-O2); SPV_KHR_16bit_storage on 1.0, SPV_KHR_8bit_storage on 1.0/1.1"
fi

# 3. live, validation layer on, both streams checked
vk_live() { # vk_live <backend> <validate 0|1>
    local be="$1" val="$2" o v out rc notes=""
    for o in O0 O2; do
        [ -x "$WORK/pc_$o" ] || "$FICSHC" -$o -I "$ROOT" --gpu=vulkan:1.0,vulkan:1.1,vulkan:1.2,vulkan:1.4 "$WORK/pc.fsc" \
            -o "$WORK/pc_$o" || fail "build pc_$o"
        for v in 1.0 1.1 1.2 1.4; do
            out="$WORK/${be}_${o}_$v"
            set +e
            FICSH_GPU_BACKEND=$be FICSH_GPU_VK_VERSION=$v FICSH_GPU_VK_VALIDATE=$val FICSH_GPU_DEBUG=1 timeout 60 \
                "$WORK/pc_$o" > "$out.out" 2> "$out.err"
            rc=$?
            set -e
            gpu_vk_val_clean "-$o $be Vulkan $v" "$out.out" "$out.err" || exit 1
            if grep -qE "^\[ficsh-gpu vulkan\] (Vulkan 1.0: )?no .*push constants" "$out.err"; then
                [ "$rc" = 4 ] && grep -qE "'g5b_pc' requires capability .*push_constant_(16|8)bit" "$out.err" ||
                    fail "-$o $be Vulkan $v without 16/8-bit push constants: expected exit 4 and 'requires capability push_constant_16bit/8bit', got exit $rc: $(head -c 400 "$out.err")"
                notes="$notes (Vulkan $v refused: no 16/8-bit push constants)"
                continue
            fi
            if [ "$v" = 1.0 ] && ! grep -q "Vulkan 1.0: 16- and 8-bit push constants enabled" "$out.err"; then
                fail "-$o $be Vulkan 1.0: the runtime did not say whether it enabled 16/8-bit push constants (exit $rc): $(head -c 400 "$out.err")"
            fi
            [ "$rc" = 0 ] || fail "-$o $be Vulkan $v: exited $rc: $(head -c 400 "$out.err")"
            grep -qx "PASS g5b_pc" "$out.out" || fail "-$o $be Vulkan $v: no PASS line: $(head -c 400 "$out.out")"
        done
    done
    local vtxt="without the validation layer"
    [ "$val" = 1 ] && vtxt="validation layer on, no message on stdout or stderr"
    echo "  ok: live $be: g5b_pc exact on Vulkan 1.0, 1.1, 1.2, 1.4$notes (-O0/-O2; $vtxt)"
}
if gpu_has vulkan "G5b live 8/16-bit push constants (hardware Vulkan)"; then
    VAL=0
    gpu_has vulkan "G5b Vulkan validation layer" validate && VAL=1
    vk_live vulkan "$VAL"
fi
if gpu_has lavapipe "G5b live 8/16-bit push constants (lavapipe)"; then
    VAL=0
    gpu_has lavapipe "G5b Vulkan validation layer (lavapipe)" validate && VAL=1
    vk_live lavapipe "$VAL"
fi

gpu_summary
echo "PASS: test_g5b_vk_validation.sh (G5b Part A)"
